#!/usr/bin/env python3
"""
Index benchmark: measures the four hot queries of GymBook with and without
their supporting indexes, and records the query plan SQLite chooses.

Runs on a throw-away copy so the shipped database is never modified.

    python3 experiments/benchmark_indexes.py
"""
import json
import os
import shutil
import sqlite3
import statistics
import tempfile
import time
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "gymbook.db")
OUT = os.path.join(ROOT, "report", "figures", "benchmark.json")

DDL = {
    "idx_booking_session": "CREATE INDEX idx_booking_session ON booking(session_id, status)",
    "idx_booking_card": "CREATE INDEX idx_booking_card ON booking(card_id, booked_at)",
    "idx_checkin_time": "CREATE INDEX idx_checkin_time ON checkin(checkin_time)",
    "idx_session_date": "CREATE INDEX idx_session_date ON class_session(session_date, status)",
    "uq_booking_active": "CREATE UNIQUE INDEX uq_booking_active ON booking(session_id, card_id)"
                         " WHERE status='booked'",
}


def connect(db):
    con = sqlite3.connect(db, isolation_level=None)   # autocommit: DDL is immediate
    con.execute("PRAGMA foreign_keys = ON")
    return con


def timed(con, sql, params, repeats):
    samples = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        con.execute(sql, params).fetchall()
        samples.append((time.perf_counter() - t0) * 1000)
    return statistics.median(samples)


def plan(con, sql, params):
    return " | ".join(r[3] for r in con.execute("EXPLAIN QUERY PLAN " + sql, params))


def main():
    tmp = tempfile.mkdtemp()
    db = os.path.join(tmp, "bench.db")
    shutil.copy(SRC, db)
    con = connect(db)

    day = con.execute(
        "SELECT session_date FROM class_session WHERE session_date >= date('now') "
        "ORDER BY session_date LIMIT 1").fetchone()[0]
    sid = con.execute("SELECT session_id FROM class_session WHERE session_date=? LIMIT 1",
                      (day,)).fetchone()[0]
    card = con.execute("SELECT card_id FROM booking LIMIT 1").fetchone()[0]
    week_ago = (date.fromisoformat(day) - timedelta(days=7)).isoformat()

    cases = [
        ("Seats left for one session",
         "SELECT COUNT(*) FROM booking WHERE session_id=? AND status='booked'",
         (sid,), ["idx_booking_session", "uq_booking_active"], 300),
        ("Member booking history",
         "SELECT b.booking_id, b.booked_at FROM booking b WHERE b.card_id=? "
         "ORDER BY b.booked_at DESC LIMIT 20",
         (card,), ["idx_booking_card"], 300),
        ("Weekly check-in report",
         "SELECT COUNT(*) FROM checkin WHERE checkin_time >= ? AND checkin_time < ?",
         (week_ago + " 00:00:00", day + " 23:59:59"), ["idx_checkin_time"], 200),
        ("One day of timetable",
         "SELECT s.session_id FROM class_session s WHERE s.session_date=? AND s.status='scheduled'",
         (day,), ["idx_session_date"], 200),
    ]

    report = []
    for label, sql, params, dropped, repeats in cases:
        # ---------------- with the index
        con.close()
        con = connect(db)
        with_ms = timed(con, sql, params, repeats)
        with_plan = plan(con, sql, params)

        # ---------------- without it
        for name in dropped:
            con.execute(f"DROP INDEX IF EXISTS {name}")
        con.close()
        con = connect(db)                       # fresh connection => fresh plan
        without_ms = timed(con, sql, params, repeats)
        without_plan = plan(con, sql, params)

        for name in dropped:
            con.execute(DDL[name])

        speedup = (without_ms / with_ms) if with_ms else float("inf")
        report.append({
            "query": label, "sql": sql,
            "with_index_ms": round(with_ms, 3),
            "without_index_ms": round(without_ms, 3),
            "speedup": round(speedup, 2),
            "plan_with": with_plan, "plan_without": without_plan,
        })
        print(f"\n{label}")
        print(f"  with index    : {with_ms:9.3f} ms   ({with_plan})")
        print(f"  without index : {without_ms:9.3f} ms   ({without_plan})")
        print(f"  speed-up      : {speedup:9.2f}x")

    con.close()
    shutil.rmtree(tmp)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(report, open(OUT, "w"), indent=2)
    print(f"\nwritten: {OUT}")


if __name__ == "__main__":
    main()
