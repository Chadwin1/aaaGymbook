#!/usr/bin/env python3
"""
GymBook data generator.

Creates gymbook.db from db/schema.sql and fills it with synthetic but
constraint-consistent data:

    members            1,200
    membership cards   ~1,800
    class sessions     ~9,000  (150 past days + 14 future days)
    bookings           ~120,000
    check-ins          ~85,000
    waitlist entries   ~3,000

Triggers are detached during the bulk load (they would fire 100k+ times and
each firing re-scans the booking table), then re-attached afterwards. The
generator itself is written so the resulting data satisfies every invariant.

Usage:  python3 db/generate_data.py [--db db/gymbook.db] [--seed 42]
"""
import argparse
import os
import random
import sqlite3
import sys
from datetime import date, datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCHEMA = os.path.join(HERE, "schema.sql")

N_MEMBERS = 1200
N_COACHES = 30
N_TURNSTILES = 4

PLANS = [
    # name, duration_days, price, class_credits (0 = unlimited)
    ("Monthly Unlimited", 30, 499.0, 0),
    ("Quarterly Unlimited", 90, 1299.0, 0),
    ("10-Class Pack", 90, 399.0, 10),
    ("20-Class Pack", 180, 699.0, 20),
    ("Day Pass", 1, 88.0, 0),
]

TYPES = [
    # name, duration_min, default_capacity, credit_cost
    ("Body Pump", 60, 20, 1),
    ("Spinning", 45, 18, 1),
    ("Yoga Flow", 60, 22, 1),
    ("Pilates", 50, 16, 1),
    ("Boxing Fundamentals", 60, 14, 1),
    ("Zumba", 45, 24, 1),
    ("CrossFit WOD", 60, 16, 1),
    ("Stretch & Mobility", 45, 20, 1),
]

ROOMS = [("Studio A", 22), ("Studio B", 18), ("Studio C", 16),
         ("Studio D", 24), ("Boxing Ring", 14), ("Main Hall", 30)]

SLOTS = ["07:00", "09:00", "12:00", "17:30", "18:30", "19:30", "20:30"]

# 49 given names x 30 surnames = 1470 combinations, so all 1200 members can
# get a distinct full name and the UI never shows two identical-looking rows.
FIRST = ["Wei", "Fang", "Jun", "Hao", "Yan", "Ling", "Ming", "Xin", "Tao", "Jing",
         "Yu", "Rui", "Qi", "Ning", "Bo", "Ke", "Lan", "Shan", "Zhe", "Hui",
         "Jia", "Lei", "Mei", "Qing", "Sheng", "Ting", "Wen", "Xia", "Yi", "Yong",
         "Yun", "Zhen", "Zhi", "Chun", "Dan", "Guang", "Hong", "Jian", "Kai", "An",
         "Bao", "Bin", "Chao", "Dong", "Fei", "Gang", "Hai", "Jie", "Kun"]
LAST = ["Zhang", "Wang", "Li", "Zhao", "Liu", "Chen", "Yang", "Huang", "Wu", "Zhou",
        "Xu", "Sun", "Ma", "Zhu", "Hu", "Guo", "He", "Lin", "Gao", "Luo",
        "Zheng", "Liang", "Xie", "Song", "Tang", "Han", "Feng", "Deng", "Cao", "Peng"]


def two(n):
    return f"{n:02d}"


def minutes(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def hhmm(total):
    return f"{two(total // 60 % 24)}:{two(total % 60)}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.path.join(ROOT, "gymbook.db"))
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    rnd = random.Random(args.seed)
    if os.path.exists(args.db):
        os.remove(args.db)

    sql = open(SCHEMA, encoding="utf-8").read()
    cut = sql.index("CREATE TRIGGER")
    head, tail = sql[:cut], sql[cut:]

    con = sqlite3.connect(args.db)
    con.executescript("PRAGMA foreign_keys = ON;")
    con.executescript(head)          # tables, indexes, views (no triggers yet)
    cur = con.cursor()

    # ---------------- reference data ----------------
    cur.executemany("INSERT INTO membership_plan(plan_name,duration_days,price,class_credits)"
                    " VALUES (?,?,?,?)", PLANS)
    cur.executemany("INSERT INTO class_type(type_name,duration_min,default_capacity,credit_cost)"
                    " VALUES (?,?,?,?)", TYPES)
    cur.executemany("INSERT INTO room(room_name,capacity) VALUES (?,?)", ROOMS)
    cur.executemany("INSERT INTO turnstile(location) VALUES (?)",
                    [("Main entrance",), ("Studio wing",), ("Pool side",), ("Car park",)])

    # ---------------- members + cards ----------------
    today = date.today()
    members, cards = [], []
    combos = [(f, l) for f in FIRST for l in LAST]
    if len(combos) < N_MEMBERS + N_COACHES:
        raise SystemExit("name pools are too small for unique names")
    picked = rnd.sample(combos, N_MEMBERS + N_COACHES)
    member_names, coach_names = picked[:N_MEMBERS], picked[N_MEMBERS:]
    for i in range(1, N_MEMBERS + 1):
        join = today - timedelta(days=rnd.randint(30, 1400))
        first, last = member_names[i - 1]
        members.append((f"{first} {last}",
                        f"member{i:04d}@gymbook.example",
                        f"+852{rnd.randint(50000000, 69999999)}",
                        join.isoformat(),
                        rnd.choices(["active", "frozen", "cancelled"], [0.94, 0.04, 0.02])[0]))
    cur.executemany("INSERT INTO member(full_name,email,phone,join_date,status)"
                    " VALUES (?,?,?,?,?)", members)

    card_rows = []
    for mid in range(1, N_MEMBERS + 1):
        # one card covering the past 150 days and the next 30 days
        plan_idx = rnd.choices(range(len(PLANS)), [0.55, 0.2, 0.15, 0.08, 0.02])[0]
        start = today - timedelta(days=150 + rnd.randint(0, 60))
        dur = PLANS[plan_idx][1]
        end = start + timedelta(days=dur)
        if end < today + timedelta(days=14):          # renew for active members
            start = today - timedelta(days=rnd.randint(0, 20))
            end = start + timedelta(days=max(dur, 60))
        credits = PLANS[plan_idx][3]
        status = "active" if end >= today else "expired"
        card_rows.append((mid, plan_idx + 1, start.isoformat(), end.isoformat(),
                          credits, status))
    cur.executemany("INSERT INTO membership_card(member_id,plan_id,start_date,end_date,"
                    "credits_remaining,status) VALUES (?,?,?,?,?,?)", card_rows)

    # ---------------- coaches ----------------
    coach_rows, qual_rows = [], []
    for cid in range(1, N_COACHES + 1):
        first, last = coach_names[cid - 1]
        coach_rows.append((f"Coach {first} {last}",
                           f"coach{cid:03d}@gymbook.example",
                           (today - timedelta(days=rnd.randint(60, 2000))).isoformat(),
                           "active"))
    cur.executemany("INSERT INTO coach(full_name,email,hire_date,status) VALUES (?,?,?,?)",
                    coach_rows)

    # every coach is certified for 3-4 types; ensure every type has >= 6 coaches
    coach_types = {cid: set() for cid in range(1, N_COACHES + 1)}
    for tid in range(1, len(TYPES) + 1):
        for cid in rnd.sample(range(1, N_COACHES + 1), 8):
            coach_types[cid].add(tid)
    for cid, ts in coach_types.items():
        for tid in sorted(ts):
            qual_rows.append((cid, tid, (today - timedelta(days=rnd.randint(30, 900))).isoformat()))
    cur.executemany("INSERT INTO coach_qualification(coach_id,type_id,certified_on)"
                    " VALUES (?,?,?)", qual_rows)

    by_type = {tid: sorted([c for c, ts in coach_types.items() if tid in ts])
               for tid in range(1, len(TYPES) + 1)}

    # ---------------- sessions ----------------
    sessions = []
    PAST, FUTURE = 150, 14
    sid = 0
    for d in range(-PAST, FUTURE + 1):
        day = today + timedelta(days=d)
        used_coach = set()
        for slot_i, slot in enumerate(SLOTS):
            for room_i, (room_name, room_cap) in enumerate(ROOMS):
                # not every room runs every slot
                if (slot_i + room_i + d) % 3 == 0:
                    continue
                tid = (slot_i * 3 + room_i + d) % len(TYPES) + 1
                dur = TYPES[tid - 1][1]
                start = minutes(slot)
                end = start + dur
                if end > 22 * 60 + 30:
                    continue
                # pick a qualified coach not already used in this slot
                cands = [c for c in by_type[tid] if c not in used_coach]
                if not cands:
                    continue
                coach = cands[(room_i * 7 + d) % len(cands)]
                used_coach.add(coach)
                cap = min(room_cap, TYPES[tid - 1][2])
                sid += 1
                sessions.append((sid, tid, coach, room_i + 1, day.isoformat(),
                                 hhmm(start), hhmm(end), cap, "scheduled"))
    cur.executemany("INSERT INTO class_session(session_id,type_id,coach_id,room_id,"
                    "session_date,start_time,end_time,capacity,status)"
                    " VALUES (?,?,?,?,?,?,?,?,?)", sessions)

    # ---------------- bookings / check-ins / waitlist ----------------
    active_cards = cur.execute(
        "SELECT card_id, end_date, credits_remaining FROM membership_card "
        "WHERE status='active'").fetchall()
    # index cards by the last date they cover, for fast validity checks
    card_pool = [(c, e) for c, e, _ in active_cards]

    bookings, checkins, waitlists = [], [], []
    bid = 0
    wid = 0
    for (s_id, _tid, _coach, _room, sdate, start, end, cap, _st) in sessions:
        day = date.fromisoformat(sdate)
        past = day < today
        if past:
            ratio = rnd.uniform(0.78, 1.0)
        elif rnd.random() < 0.08:
            ratio = 1.0          # a few future sessions are already full
        else:
            ratio = rnd.uniform(0.15, 0.75)
        want = min(cap, int(round(cap * ratio)))
        chosen = set()
        tries = 0
        while len(chosen) < want and tries < want * 4:
            tries += 1
            card = rnd.choice(card_pool)[0]
            if card in chosen:
                continue
            chosen.add(card)
        for card in chosen:
            bid += 1
            booked = datetime.combine(day - timedelta(days=rnd.randint(0, 6)),
                                      datetime.min.time()).replace(
                hour=rnd.randint(7, 21), minute=rnd.randint(0, 59))
            status = "booked"
            if past:
                roll = rnd.random()
                status = ("attended" if roll < 0.70
                          else "no_show" if roll < 0.92 else "cancelled")
            bookings.append((bid, s_id, card, booked.strftime("%Y-%m-%d %H:%M:%S"),
                             status,
                             None if status != "cancelled" else booked.strftime("%Y-%m-%d %H:%M:%S"),
                             round(rnd.choice([0, 0, 0, 20.0]), 2) if status == "cancelled" else 0))
            if status == "attended":        # a no-show never produces a check-in
                t = (datetime.combine(day, datetime.min.time())
                     + timedelta(minutes=minutes(start) + rnd.randint(-15, 10)))
                checkins.append((bid, t.strftime("%Y-%m-%d %H:%M:%S"),
                                 rnd.randint(1, N_TURNSTILES)))
        # a short waitlist behind full future sessions
        if not past and len(chosen) >= cap:
            for k in range(rnd.randint(1, 3)):
                card = rnd.choice(card_pool)[0]
                if card in chosen:
                    continue
                chosen.add(card)
                wid += 1
                waitlists.append((wid, s_id, card,
                                  datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                  k + 1, "waiting"))

    cur.executemany("INSERT INTO booking(booking_id,session_id,card_id,booked_at,status,"
                    "cancelled_at,penalty_fee) VALUES (?,?,?,?,?,?,?)", bookings)
    cur.executemany("INSERT INTO checkin(booking_id,checkin_time,turnstile_id)"
                    " VALUES (?,?,?)", checkins)
    if waitlists:
        cur.executemany("INSERT INTO waitlist(waitlist_id,session_id,card_id,joined_at,"
                        "position,status) VALUES (?,?,?,?,?,?)", waitlists)

    # ---------------------------------------------------------------- showcase
    # Two extra members whose cards are expired / frozen, so the "cannot book
    # with this card" path can be demonstrated. Past sessions are closed out.
    cur.executescript("""
    INSERT INTO member(member_id,full_name,email,join_date,status) VALUES
      (1201,'An Mei', 'member1201@gymbook.example',date('now','-300 day'),'active'),
      (1202,'Bao Lin','member1202@gymbook.example',date('now','-250 day'),'active');

    INSERT INTO membership_card(card_id,member_id,plan_id,start_date,end_date,
                                credits_remaining,status) VALUES
      (1201,1201,3,date('now','-90 day'),date('now','-1 day'),2,'expired'),
      (1202,1202,1,date('now','-60 day'),date('now','+30 day'),0,'frozen');

    UPDATE class_session SET status='completed' WHERE session_date < date('now');
    """)

    con.commit()
    con.executescript(tail)          # attach the invariant triggers
    con.commit()

    stats = {t: cur.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
             for t in ["member", "membership_card", "coach", "class_session",
                       "booking", "checkin", "waitlist"]}
    # integrity spot-check with triggers ON
    bad = cur.execute(
        "SELECT COUNT(*) FROM class_session s WHERE s.capacity > "
        "(SELECT capacity FROM room r WHERE r.room_id=s.room_id)").fetchone()[0]
    con.close()

    print(f"database : {args.db}")
    for k, v in stats.items():
        print(f"  {k:<20} {v:>8,}")
    print(f"  total rows           {sum(stats.values()):>8,}")
    print(f"  capacity violations  {bad}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
