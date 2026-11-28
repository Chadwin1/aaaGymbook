# GymBook — Gym Membership and Class-Booking Database System

DSC5003 *Storing and Retrieving Data* — Group Project, **Track 1: Database Application Development**.

A gym sells time-limited memberships and runs coach-led group classes. GymBook models the
whole operation in one relational schema and makes two invariants unbreakable from any
client:

* a class session is **never oversold**, and
* an **expired or frozen membership** can never be used.

Both are enforced by the database itself (constraints + triggers), not by the application.

---

## 1. Quick start

```bash
# 1 + 2. build the database if needed, then start the app
./run.sh                       # http://127.0.0.1:5055
```

`run.sh` changes into its own directory first, so it works from anywhere and the space in
`dsc 5003` never has to be quoted by hand. Equivalent manual form:

```bash
python3 db/generate_data.py            # only the first time
python3 "app/server.py"                # quotes are required by the space in the path

# 3. optional: re-run the evidence
python3 tests/test_constraints.py
python3 experiments/benchmark_indexes.py
python3 experiments/concurrency.py
```

Requirements: Python 3.9+ and Flask (`pip install -r requirements.txt`). Everything else is
the standard library. The database is a single SQLite file, so there is nothing to install
and nothing to configure.

> **Port note.** The demo runs on port **5055** on purpose: on macOS the AirPlay Receiver
> already listens on 5000 and answers with `403 Forbidden`.

---

## 2. Repository layout

```
gymbook/
├─ db/
│  ├─ schema.sql            tables, indexes, views and 10 triggers (the whole design)
│  └─ generate_data.py      seeded generator: ~120k constraint-consistent rows
├─ app/
│  ├─ server.py             Flask routes (controllers)
│  ├─ db.py                 connection handling, BEGIN IMMEDIATE transaction helper
│  ├─ templates/            Jinja2 views
│  └─ static/style.css
├─ tests/
│  └─ test_constraints.py   7 failure scenarios, all rejected by the database
└─ experiments/
   ├─ benchmark_indexes.py  with/without index, EXPLAIN QUERY PLAN, median of 200–300 runs
   ├─ concurrency.py        8 threads racing for the last seat + lost-update demo
   └─ gen_er.py             ER diagram source (generated figure kept outside the repo)
```

`report/` is not versioned: the PDF is submitted separately.

---

## 3. Sign-in and role-based views

Four demo accounts, **one password for all of them: `7777777`**

| Username | Role | What they see |
|---|---|---|
| `member` | Member | Timetable (own card only), My bookings |
| `desk` | Front desk | Timetable, Members, Front desk |
| `coach` | Coach | My timetable, Request a class |
| `manager` | Manager | Dashboard (approvals, reset), Timetable (read-only), Members, Coaches |

The session carries the role; a guard rejects any page **or action** outside it (book, cancel,
check-in and no-show included). A member's view is narrowed to their own membership card.

Credentials live in an `app_user` table with SHA-256 hashes, created by the application at
start-up — deliberately **not** in `schema.sql`, because authentication is an application
concern rather than part of the gym's domain model. It is demo-grade: a fixed salt and one
shared password (see §7.5 of the report).

## 4. Data model

Twelve relations in five modules:

| Module | Relations / workflow |
|---|---|
| Membership | `member`, `membership_plan`, `membership_card` |
| Scheduling | `coach`, `class_type`, `coach_qualification`, `room`, `class_session` |
| Booking | `booking`, `waitlist` |
| Approval | coaches propose a class (`pending`); a manager approves or rejects it |
| Access | `turnstile`, `checkin` |

Key design decisions (argued in §5.3 of the report):

* Every relation is in **BCNF**; the functional dependencies are listed in the report.
* `membership_card` stores the `[start_date, end_date]` **interval** — booking validity is a
  range comparison against the *session* date, not against `today`.
* `seats_left` is **derived** through `v_session_availability`, never stored.
* `coach_qualification` resolves the M:N relationship between coaches and class types.
* A partial unique index (`WHERE status='booked'`) allows one live booking per member per
  session while keeping cancelled history.

### Triggers

| Trigger | Invariant |
|---|---|
| `trg_card_no_overlap_ins` / `_upd` | a member cannot hold two overlapping active cards |
| `trg_session_coach_qualified` | coach must be certified for the class type |
| `trg_session_coach_conflict` | coach cannot teach two overlapping sessions |
| `trg_session_room_conflict` | room cannot host two overlapping sessions |
| `trg_session_capacity_room` | session capacity ≤ room capacity |
| `trg_booking_card_valid` | card must cover the session date and have credits |
| `trg_booking_no_oversell` | the (capacity+1)-th confirmed booking is rejected |
| `trg_booking_consume_credit` / `_refund_credit` | credits move exactly once |
| `trg_checkin_valid` | check-in needs a live booking on the session date |

A coach's new class is inserted as `status='pending'`. The same conflict, qualification and
capacity triggers run on that insert, so a clash is rejected at submit time; the timetable only
reads `scheduled`, so unapproved classes never reach members.

---

## 5. Measured results

Median of 200–300 runs on a scratch copy; plans from `EXPLAIN QUERY PLAN`.

| Query | with index | without | speed-up |
|---|---:|---:|---:|
| Seats left for one session | 0.003 ms | 0.931 ms | **273×** |
| Member booking history | 0.006 ms | 1.042 ms | **165×** |
| Weekly check-in report | 0.023 ms | 0.634 ms | **28×** |
| One day of timetable | 0.005 ms | 0.072 ms | **13×** |

Eight threads, one free seat:

| Configuration | booked | oversold | succeeded | cleanly refused | rejected by error |
|---|---:|---:|---:|---:|---:|
| no guard | 8 | **7** | 8 | 0 | 0 |
| trigger only | 1 | 0 | 1 | 0 | 7 |
| trigger + app transaction | 1 | 0 | 1 | **7** | 0 |

Lost update on the credit counter (2 threads, 1 credit): naive read-modify-write charges
**2** classes against one credit; `UPDATE … SET credits = credits - 1 WHERE credits > 0`
charges **1**.

---

## 6. Concurrency notes

SQLite has a single writer for the whole database, so `BEGIN DEFERRED` (Python's default)
lets two readers both pass the capacity check before either writes. The application
therefore uses `BEGIN IMMEDIATE` (`db.write_transaction`) so the read-check-write sequence
holds the write lock from the start, and WAL mode keeps readers from queueing behind it.
The experiment in `experiments/concurrency.py` is the evidence for that choice.

---

## 7. Resetting the demo data

`db/generate_data.py` also writes a pristine snapshot to `db/seed.db`. Restore it either
from the dashboard (sign in as `manager` → **Reset demo data**) or without the app running:

```bash
python3 db/reset.py
```

Resetting drops everything done through the interface, so run it right before recording.

---

## 8. Team

| Name | Undergraduate major |
|---|---|
| YU Rui | Data Science |
| ZIYU KANG | Computer Science |
| YUXIN YUAN | Mathematics |
| ZHANG Chenbing | Data Science |

Lecture group C61 (1–4 pm), DSC5003, Semester A 2026/27.
