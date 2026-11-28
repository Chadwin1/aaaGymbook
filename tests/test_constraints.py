#!/usr/bin/env python3
"""
Invariant tests: every rule described in the report is checked against a
throw-away copy of the database.  Run with:  python3 tests/test_constraints.py
"""
import os
import shutil
import sqlite3
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "gymbook.db")

results = []


def expect_abort(con, sql, params=(), label=""):
    try:
        con.execute(sql, params)
        con.commit()
        ok = False
    except sqlite3.IntegrityError as e:
        ok = True
        msg = str(e)
    except sqlite3.DatabaseError as e:
        ok = True
        msg = str(e)
    else:
        msg = "no error raised"
    results.append((label, ok, msg))


def main():
    tmp = tempfile.mkdtemp()
    db = os.path.join(tmp, "t.db")
    shutil.copy(SRC, db)
    con = sqlite3.connect(db)
    con.executescript("PRAGMA foreign_keys = ON;")
    cur = con.cursor()

    today = cur.execute("SELECT date('now')").fetchone()[0]
    future = cur.execute(
        "SELECT session_id, capacity, session_date FROM class_session "
        "WHERE session_date > ? AND status='scheduled' ORDER BY session_date LIMIT 1",
        (today,)).fetchone()
    sid, cap, sdate = future

    # fixtures: one member with a valid card, one with an expired card
    cur.execute("INSERT INTO member(full_name,email,join_date,status)"
                " VALUES ('Test Valid','test.valid@example.com',?,'active')", (today,))
    valid_mid = cur.lastrowid
    cur.execute("INSERT INTO membership_card(member_id,plan_id,start_date,end_date,"
                "credits_remaining,status) VALUES (?,1,date(?,'-5 day'),date(?,'+60 day'),0,'active')",
                (valid_mid, today, today))

    cur.execute("INSERT INTO member(full_name,email,join_date,status)"
                " VALUES ('Test Expired','test.expired@example.com',?,'active')", (today,))
    exp_mid = cur.lastrowid
    cur.execute("INSERT INTO membership_card(member_id,plan_id,start_date,end_date,"
                "credits_remaining,status) VALUES (?,1,date(?,'-90 day'),date(?,'-30 day'),0,'expired')",
                (exp_mid, today, today))
    con.commit()

    good_card = cur.execute("SELECT card_id FROM membership_card WHERE member_id=?",
                            (valid_mid,)).fetchone()[0]

    # 1. expired card cannot book
    bad_card = cur.execute("SELECT card_id FROM membership_card WHERE member_id=?",
                           (exp_mid,)).fetchone()[0]
    expect_abort(con,
                 "INSERT INTO booking(session_id,card_id,booked_at,status) VALUES (?,?,?, 'booked')",
                 (sid, bad_card, f"{today} 10:00:00"), "expired card is rejected")

    # 2. duplicate active booking
    con.execute("INSERT INTO booking(session_id,card_id,booked_at,status) VALUES (?,?,?, 'booked')",
                (sid, good_card, f"{today} 10:00:00"))
    con.commit()
    expect_abort(con,
                 "INSERT INTO booking(session_id,card_id,booked_at,status) VALUES (?,?,?, 'booked')",
                 (sid, good_card, f"{today} 10:01:00"), "duplicate booking is rejected")

    # 3. oversell — fill the session then add one more
    filled = cur.execute("SELECT COUNT(*) FROM booking WHERE session_id=? AND status='booked'",
                         (sid,)).fetchone()[0]
    free = cap - filled
    cards = [r[0] for r in cur.execute(
        "SELECT card_id FROM membership_card WHERE status='active' "
        "AND date(start_date)<=date(?) AND date(end_date)>=date(?) LIMIT ?",
        (sdate, sdate, free + 2)).fetchall()]
    for c in cards[:free]:
        con.execute("INSERT INTO booking(session_id,card_id,booked_at,status) VALUES (?,?,?, 'booked')",
                    (sid, c, f"{today} 10:02:00"))
    con.commit()
    expect_abort(con,
                 "INSERT INTO booking(session_id,card_id,booked_at,status) VALUES (?,?,?, 'booked')",
                 (sid, cards[free], f"{today} 10:03:00"), "oversell is rejected")

    # 4. overlapping membership card
    expect_abort(con,
                 "INSERT INTO membership_card(member_id,plan_id,start_date,end_date,"
                 "credits_remaining,status) VALUES (?,1,?,?,10,'active')",
                 (valid_mid, today, today), "overlapping membership card is rejected")

    # 5. coach double-booking
    s = cur.execute("SELECT coach_id,session_date,start_time,end_time FROM class_session "
                    "WHERE status='scheduled' LIMIT 1").fetchone()
    expect_abort(con,
                 "INSERT INTO class_session(type_id,coach_id,room_id,session_date,"
                 "start_time,end_time,capacity) VALUES (1,?,1,?,?,?,10)",
                 (s[0], s[1], s[2], s[3]), "coach conflict is rejected")

    # 6. unqualified coach
    pair = cur.execute(
        "SELECT c.coach_id, t.type_id FROM coach c CROSS JOIN class_type t "
        "WHERE NOT EXISTS (SELECT 1 FROM coach_qualification q "
        "WHERE q.coach_id=c.coach_id AND q.type_id=t.type_id) LIMIT 1").fetchone()
    if pair:
        expect_abort(con,
                     "INSERT INTO class_session(type_id,coach_id,room_id,session_date,"
                     "start_time,end_time,capacity) VALUES (?,?,1,'2030-01-01','07:00','08:00',10)",
                     (pair[1], pair[0]), "unqualified coach is rejected")

    # 7. check-in without a booking
    expect_abort(con,
                 "INSERT INTO checkin(booking_id,checkin_time,turnstile_id) "
                 "VALUES ((SELECT MAX(booking_id)+1 FROM booking), ?, 1)",
                 (f"{today} 08:00:00",), "check-in without booking is rejected")

    con.close()
    shutil.rmtree(tmp)

    width = max(len(r[0]) for r in results)
    failed = 0
    for label, ok, msg in results:
        print(f"[{'PASS' if ok else 'FAIL'}] {label:<{width}}  {msg if not ok else ''}")
        failed += 0 if ok else 1
    print(f"\n{len(results) - failed}/{len(results)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
