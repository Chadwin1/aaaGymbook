#!/usr/bin/env python3
"""
Concurrency experiment: what happens when several members try to take the last
seat of the same class at the same moment.

Three configurations are compared on an identical copy of the database:

  A. no guard        - read the count, then insert (the classic TOCTOU bug)
  B. trigger only    - the invariant trigger rejects the extra row
  C. app transaction - BEGIN IMMEDIATE + re-check inside the lock

plus a lost-update demo on the membership card's credit counter.

    python3 experiments/concurrency.py
"""
import json
import os
import shutil
import sqlite3
import tempfile
import threading
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "gymbook.db")
OUT = os.path.join(ROOT, "report", "figures", "concurrency.json")

N_THREADS = 8


def fresh_db(tmp):
    path = os.path.join(tmp, "race.db")
    shutil.copy(SRC, path)
    con = sqlite3.connect(path, isolation_level=None)
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    # a session with exactly one free seat
    sid = con.execute("""
        SELECT s.session_id FROM class_session s
        WHERE s.session_date = date('now','+1 day') AND s.status='scheduled'
          AND (SELECT COUNT(*) FROM booking b
                WHERE b.session_id=s.session_id AND b.status='booked') < s.capacity
        LIMIT 1""").fetchone()[0]
    con.execute("UPDATE class_session SET capacity=1 WHERE session_id=?", (sid,))
    # make sure it is empty again
    con.execute("DELETE FROM booking WHERE session_id=?", (sid,))
    con.commit()
    cards = [r[0] for r in con.execute("""
        SELECT card_id FROM membership_card WHERE status='active'
          AND date(start_date) <= date('now','+1 day')
          AND date(end_date)   >= date('now','+1 day')
        LIMIT ?""", (N_THREADS,)).fetchall()]
    con.close()
    return path, sid, cards


def run(path, sid, cards, mode):
    barrier = threading.Barrier(len(cards))
    out = []
    lock = threading.Lock()

    def worker(card):
        con = sqlite3.connect(path, timeout=10, isolation_level=None,
                              check_same_thread=False)
        con.execute("PRAGMA foreign_keys = ON")
        con.execute("PRAGMA busy_timeout = 5000")
        barrier.wait()
        try:
            if mode == "app":
                con.execute("BEGIN IMMEDIATE")
            n = con.execute("SELECT COUNT(*) FROM booking "
                            "WHERE session_id=? AND status='booked'", (sid,)).fetchone()[0]
            cap = con.execute("SELECT capacity FROM class_session "
                              "WHERE session_id=?", (sid,)).fetchone()[0]
            # widening the window makes the race deterministic
            for _ in range(20000):
                pass
            if mode == "app" and n >= cap:
                con.execute("ROLLBACK")
                with lock:
                    out.append(("full", None))
                return
            con.execute("INSERT INTO booking(session_id,card_id,booked_at,status)"
                        " VALUES (?,?,datetime('now'),'booked')", (sid, card))
            if mode == "app":
                con.execute("COMMIT")
            with lock:
                out.append(("ok", None))
        except sqlite3.IntegrityError as e:
            if mode == "app":
                try:
                    con.execute("ROLLBACK")
                except Exception:
                    pass
            with lock:
                out.append(("rejected", str(e)))
        except sqlite3.OperationalError as e:
            with lock:
                out.append(("locked", str(e)))
        finally:
            con.close()

    threads = [threading.Thread(target=worker, args=(c,)) for c in cards]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return out


def measure(tmp, mode, drop_guard=False):
    path, sid, cards = fresh_db(tmp)
    if drop_guard:
        con = sqlite3.connect(path, isolation_level=None)
        con.execute("DROP TRIGGER IF EXISTS trg_booking_no_oversell")
        con.close()
    res = run(path, sid, cards, mode)
    con = sqlite3.connect(path, isolation_level=None)
    booked = con.execute("SELECT COUNT(*) FROM booking WHERE session_id=? AND status='booked'",
                         (sid,)).fetchone()[0]
    cap = con.execute("SELECT capacity FROM class_session WHERE session_id=?",
                      (sid,)).fetchone()[0]
    con.close()
    kinds = Counter(k for k, _ in res)
    return {
        "mode": mode,
        "guard": "none" if drop_guard else ("trigger" if mode != "app" else "trigger + app transaction"),
        "threads": len(cards),
        "capacity": cap,
        "booked": booked,
        "oversold": max(0, booked - cap),
        "ok": kinds.get("ok", 0),
        "full": kinds.get("full", 0),
        "rejected": kinds.get("rejected", 0),
        "locked": kinds.get("locked", 0),
        "messages": sorted({m for _, m in res if m}),
    }


def lost_update(tmp):
    """Two threads each spend the last credit on the same card."""
    path = os.path.join(tmp, "credit.db")
    shutil.copy(SRC, path)
    con = sqlite3.connect(path, isolation_level=None)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("INSERT INTO member(full_name,email,join_date,status)"
                " VALUES ('Credit Test','credit.test@example.com',date('now'),'active')")
    mid = con.execute("SELECT last_insert_rowid()").fetchone()[0]
    con.execute("INSERT INTO membership_card(member_id,plan_id,start_date,end_date,"
                "credits_remaining,status) VALUES (?,3,date('now'),date('now','+60 day'),1,'active')",
                (mid,))
    card = con.execute("SELECT last_insert_rowid()").fetchone()[0]
    con.close()

    barrier = threading.Barrier(2)
    results = []

    def spend(naive):
        c = sqlite3.connect(path, timeout=10, isolation_level=None)
        c.execute("PRAGMA busy_timeout = 5000")
        barrier.wait()
        if naive:
            left = c.execute("SELECT credits_remaining FROM membership_card "
                             "WHERE card_id=?", (card,)).fetchone()[0]
            for _ in range(20000):
                pass
            if left > 0:
                c.execute("UPDATE membership_card SET credits_remaining=? WHERE card_id=?",
                          (left - 1, card))
                results.append(1)
        else:
            cur = c.execute("UPDATE membership_card SET credits_remaining = credits_remaining - 1"
                            " WHERE card_id=? AND credits_remaining > 0", (card,))
            results.append(1 if cur.rowcount else 0)
        c.close()

    for naive in (True, False):
        results.clear()
        for _ in range(2):
            pass
        t1 = threading.Thread(target=spend, args=(naive,))
        t2 = threading.Thread(target=spend, args=(naive,))
        t1.start(); t2.start(); t1.join(); t2.join()
        c = sqlite3.connect(path, isolation_level=None)
        left = c.execute("SELECT credits_remaining FROM membership_card WHERE card_id=?",
                         (card,)).fetchone()[0]
        c.close()
        yield ("naive read-modify-write" if naive else "atomic UPDATE ... WHERE credits > 0",
               sum(results), left)
        # reset
        c = sqlite3.connect(path, isolation_level=None)
        c.execute("UPDATE membership_card SET credits_remaining=1 WHERE card_id=?", (card,))
        c.close()


def main():
    tmp = tempfile.mkdtemp()
    rows = [
        measure(tmp, "naive", drop_guard=True),
        measure(tmp, "naive", drop_guard=False),
        measure(tmp, "app", drop_guard=False),
    ]

    print(f"\n{N_THREADS} threads race for 1 seat\n")
    print(f"{'configuration':<34}{'booked':>7}{'oversold':>10}{'ok':>5}{'full':>6}{'rejected':>10}{'locked':>8}")
    print("-" * 80)
    for r in rows:
        print(f"{r['guard']:<34}{r['booked']:>7}{r['oversold']:>10}"
              f"{r['ok']:>5}{r['full']:>6}{r['rejected']:>10}{r['locked']:>8}")
    for r in rows:
        if r["messages"]:
            print(f"  {r['guard']}: {r['messages'][0]}")

    credit = []
    print("\nLost update on credits (2 threads, 1 credit left)\n")
    print(f"{'write pattern':<44}{'charges':>9}{'credits left':>14}")
    print("-" * 67)
    for label, charges, left in lost_update(tmp):
        print(f"{label:<44}{charges:>9}{left:>14}")
        credit.append({"pattern": label, "charges": charges, "credits_left": left})

    shutil.rmtree(tmp)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"seat_race": rows, "lost_update": credit}, open(OUT, "w"), indent=2)
    print(f"\nwritten: {OUT}")


if __name__ == "__main__":
    main()
