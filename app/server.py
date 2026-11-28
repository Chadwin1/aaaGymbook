"""GymBook - Flask application.

Run:  python3 app/server.py      (http://127.0.0.1:5055)
"""
import os
import sqlite3
import sys
from datetime import date, datetime, timedelta

from flask import (Flask, flash, g, jsonify, make_response, redirect,
                   render_template, request, session, url_for)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db as dbm  # noqa: E402

app = Flask(__name__)
app.secret_key = "dsc5003-gymbook"

app.teardown_appcontext(dbm.close_db)

if os.path.exists(dbm.DB_PATH):
    _con = dbm.connect()
    dbm.ensure_auth(_con)
    _con.commit()
    _con.close()

# --------------------------------------------------------------- roles
# Four demo accounts, one per role. Credentials live in the app_user table
# (see db.ensure_auth); they are deliberately outside schema.sql because
# authentication is an application concern, not part of the domain model.
ROLES = {
    # page endpoints *and* the POST actions each role may perform
    "member":  ("Member",     {"timetable", "me", "member_detail", "coach_detail",
                               "book", "waitlist", "cancel"}),
    "desk":    ("Front desk", {"timetable", "members", "member_detail", "desk",
                               "coach_detail", "book", "waitlist", "cancel",
                               "checkin", "noshow"}),
    "coach":   ("Coach",      {"coaches", "coach_detail", "request_class"}),
    "manager": ("Manager",    {"index", "timetable", "members", "member_detail",
                               "coaches", "coach_detail", "reset_data",
                               "approve", "reject"}),
}
ROLE_HOME = {"member": "timetable", "desk": "desk",
             "coach": "coaches", "manager": "index"}
NAV = {
    "member":  [("Timetable", "timetable"), ("My bookings", "me")],
    "desk":    [("Timetable", "timetable"), ("Members", "members"),
                ("Front desk", "desk")],
    "coach":   [("My timetable", "coaches"), ("Request a class", "request_class")],
    "manager": [("Dashboard", "index"), ("Timetable", "timetable"),
                ("Members", "members"), ("Coaches", "coaches")],
}
PUBLIC_ENDPOINTS = {"login", "static"}


@app.before_request
def guard_role():
    if request.endpoint in (None,) + tuple(PUBLIC_ENDPOINTS):
        return None
    if "role" not in session:
        return redirect(url_for("login", next=request.path))
    g.role = session["role"]
    g.user = session.get("user", "")
    if request.endpoint in ("logout",):
        return None
    if request.endpoint.startswith("api_"):
        return None
    if request.endpoint not in ROLES[g.role][1]:
        return redirect(url_for(ROLE_HOME[g.role]))
    return None


@app.context_processor
def inject_role():
    role = session.get("role", "manager")
    if role not in ROLES:
        role = "manager"
    return {
        "role": role,
        "role_label": ROLES[role][0],
        "user_name": session.get("user", ""),
        "nav_items": [(label, url_for(endpoint)) for label, endpoint in NAV[role]],
    }


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip().lower()
        password = request.form.get("password") or ""
        row = dbm.query("SELECT * FROM app_user WHERE username=?", (username,), one=True)
        if row and row["password_hash"] == dbm.hash_password(username, password):
            session.clear()
            session["role"] = row["role"]
            name = row["display_name"]
            if row["role"] == "member" and row["member_id"]:
                who = dbm.query("SELECT full_name FROM member WHERE member_id=?",
                                (row["member_id"],), one=True)
                if who:
                    name = who["full_name"]       # show the person, not the role
            elif row["role"] == "coach" and row["coach_id"]:
                who = dbm.query("SELECT full_name FROM coach WHERE coach_id=?",
                                (row["coach_id"],), one=True)
                if who:
                    name = who["full_name"]
            session["user"] = name
            session["member_id"] = row["member_id"]
            session["coach_id"] = row["coach_id"]
            nxt = request.args.get("next")
            return redirect(nxt if nxt and nxt.startswith("/") else
                            url_for(ROLE_HOME[row["role"]]))
        flash("Wrong username or password.", "err")
    return render_template("login.html", accounts=dbm.ACCOUNTS,
                           password=dbm.DEMO_PASSWORD)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/me")
def me():
    member_id = session.get("member_id")
    if not member_id:
        return redirect(url_for("timetable"))
    return redirect(url_for("member_detail", member_id=member_id))


# ---------------------------------------------------------------- helpers
def today_str():
    return date.today().isoformat()


def day_at_offset(offset):
    return (date.today() + timedelta(days=int(offset))).isoformat()


def resolve_card(card_id):
    """A signed-in member always acts on their own card; the card_id submitted by
    the form (or left over in a cookie) is ignored for that role."""
    member_id = session.get("member_id")
    if not member_id:
        return card_id
    row = dbm.query("""
        SELECT card_id FROM membership_card
        WHERE member_id = ? AND status = 'active'
          AND date('now','localtime') BETWEEN date(start_date) AND date(end_date)
        ORDER BY end_date DESC LIMIT 1""", (member_id,), one=True)
    return row["card_id"] if row else None


def card_choices():
    return dbm.query("""
        SELECT c.card_id, m.member_id, m.full_name, p.plan_name,
               c.start_date, c.end_date, c.credits_remaining, p.class_credits
        FROM membership_card c
        JOIN member m          ON m.member_id = c.member_id
        JOIN membership_plan p ON p.plan_id  = c.plan_id
        WHERE c.status = 'active'
          AND date('now','localtime') BETWEEN date(c.start_date) AND date(c.end_date)
        ORDER BY m.full_name
        LIMIT 2000
    """)


def sessions_for(day, only_open=False):
    sql = """
        SELECT s.session_id, s.session_date, s.start_time, s.end_time,
               t.type_name, t.credit_cost, co.coach_id, co.full_name AS coach,
               r.room_name, s.capacity,
               (SELECT COUNT(*) FROM booking b
                 WHERE b.session_id = s.session_id AND b.status = 'booked') AS booked,
               (SELECT COUNT(*) FROM waitlist w
                 WHERE w.session_id = s.session_id AND w.status = 'waiting') AS waiting
        FROM class_session s
        JOIN class_type t ON t.type_id   = s.type_id
        JOIN coach co     ON co.coach_id = s.coach_id
        JOIN room r       ON r.room_id   = s.room_id
        WHERE s.session_date = ? AND s.status = 'scheduled'
    """
    rows = [dict(r) for r in dbm.query(sql, (day,))]
    for r in rows:
        r["seats_left"] = r["capacity"] - r["booked"]
    if only_open:
        rows = [r for r in rows if r["seats_left"] > 0]
    return rows


# ---------------------------------------------------------------- views
@app.route("/")
def index():
    day = today_str()
    sessions = sessions_for(day)
    kpi = dbm.query("""
        SELECT
          (SELECT COUNT(*) FROM class_session WHERE session_date = ?)              AS sessions_today,
          (SELECT COUNT(*) FROM booking b JOIN class_session s ON s.session_id=b.session_id
            WHERE s.session_date = ? AND b.status='booked')                       AS booked_today,
          (SELECT COUNT(*) FROM checkin WHERE date(checkin_time) = ?)             AS checkins_today,
          (SELECT COUNT(*) FROM waitlist WHERE status='waiting')                  AS waiting_total
    """, (day, day, day), one=True)
    util = None
    if sessions:
        cap = sum(s["capacity"] for s in sessions)
        booked = sum(s["booked"] for s in sessions)
        util = round(100 * booked / cap, 1) if cap else 0
    week = [{"day": day_at_offset(i), "sessions": len(sessions_for(day_at_offset(i)))}
            for i in range(7)]
    pending = dbm.query("""
        SELECT s.session_id, s.session_date, s.start_time, s.end_time, s.capacity,
               s.requested_at, t.type_name, r.room_name, co.full_name AS coach
        FROM class_session s
        JOIN class_type t ON t.type_id = s.type_id
        JOIN room r       ON r.room_id = s.room_id
        JOIN coach co     ON co.coach_id = s.coach_id
        WHERE s.status = 'pending'
        ORDER BY s.requested_at LIMIT 20""")
    return render_template("index.html", sessions=sessions, kpi=kpi, util=util,
                           day=day, week=week, pending=pending, active="home")


@app.route("/timetable")
def timetable():
    offset = request.args.get("day", 0)
    try:
        offset = int(offset)
    except ValueError:
        offset = 0
    day = day_at_offset(offset)
    sessions = sessions_for(day)
    cards = card_choices()
    if g.role == "member" and session.get("member_id"):
        cards = [c for c in cards if c["member_id"] == session["member_id"]]
        sel = cards[0]["card_id"] if cards else None      # never trust the cookie
    else:
        if g.role == "manager":
            sel = None                                  # read-only view
        else:
            sel = (request.args.get("card_id", type=int)
                   or request.cookies.get("card_id", type=int)
                   or (cards[0]["card_id"] if cards else None))
    resp = make_response(render_template(
        "timetable.html", sessions=sessions, day=day, offset=offset,
        cards=cards, sel=sel, active="timetable", today=today_str()))
    if sel:
        resp.set_cookie("card_id", str(sel), max_age=7 * 24 * 3600)
    return resp


@app.route("/book", methods=["POST"])
def book():
    session_id = request.form.get("session_id", type=int)
    card_id = resolve_card(request.form.get("card_id", type=int))
    offset = request.form.get("offset", 0)

    def do(con):
        row = con.execute(
            "SELECT s.capacity, s.session_date, s.status,"
            " (SELECT COUNT(*) FROM booking b WHERE b.session_id=s.session_id"
            "  AND b.status='booked') AS booked"
            " FROM class_session s WHERE s.session_id=?", (session_id,)).fetchone()
        if row is None or row["status"] != "scheduled":
            raise ValueError("Session not available.")
        if row["booked"] >= row["capacity"]:
            raise ValueError("Class is full - please join the waitlist.")
        con.execute("INSERT INTO booking(session_id,card_id,booked_at,status)"
                    " VALUES (?,?,?,'booked')",
                    (session_id, card_id, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        return con.execute("SELECT last_insert_rowid()").fetchone()[0]

    try:
        bid = dbm.write_transaction(do)
        flash(f"Booked. Booking #{bid}.", "ok")
    except (ValueError, sqlite3.IntegrityError) as e:
        flash(str(e), "err")
    return redirect(url_for("timetable", day=offset, card_id=card_id))


@app.route("/waitlist", methods=["POST"])
def join_waitlist():
    session_id = request.form.get("session_id", type=int)
    card_id = resolve_card(request.form.get("card_id", type=int))
    offset = request.form.get("offset", 0)

    def do(con):
        pos = con.execute("SELECT COALESCE(MAX(position),0)+1 FROM waitlist"
                          " WHERE session_id=?", (session_id,)).fetchone()[0]
        con.execute("INSERT INTO waitlist(session_id,card_id,joined_at,position,status)"
                    " VALUES (?,?,?,?,'waiting')",
                    (session_id, card_id, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), pos))
        return pos

    try:
        pos = dbm.write_transaction(do)
        flash(f"Joined the waitlist at position {pos}.", "ok")
    except sqlite3.IntegrityError as e:
        flash(str(e), "err")
    return redirect(url_for("timetable", day=offset, card_id=card_id))


@app.route("/cancel", methods=["POST"])
def cancel():
    booking_id = request.form.get("booking_id", type=int)
    back = request.form.get("back", "/")
    fee = 0.0

    def do(con):
        row = con.execute("""
            SELECT b.booking_id, b.card_id, b.status, s.session_date, s.start_time, s.session_id
            FROM booking b JOIN class_session s ON s.session_id=b.session_id
            WHERE b.booking_id=?""", (booking_id,)).fetchone()
        if row is None or row["status"] != "booked":
            raise ValueError("Booking cannot be cancelled.")
        start = datetime.fromisoformat(f"{row['session_date']}T{row['start_time']}:00")
        fee = 20.0 if (start - datetime.now()).total_seconds() < 2 * 3600 else 0.0
        con.execute("UPDATE booking SET status='cancelled', cancelled_at=?, penalty_fee=?"
                    " WHERE booking_id=?",
                    (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), fee, booking_id))
        _promote_waitlist(con, row["session_id"], row["card_id"])
        return row["session_id"]

    try:
        dbm.write_transaction(do)
        flash(f"Cancelled. Penalty HK${fee:.0f}.", "ok")
    except (ValueError, sqlite3.IntegrityError) as e:
        flash(str(e), "err")
    return redirect(back)


def _promote_waitlist(con, session_id, freed_card_id):
    """Give the freed seat to the first member who can actually take it."""
    rows = con.execute("SELECT waitlist_id, card_id, position FROM waitlist"
                       " WHERE session_id=? AND status='waiting' ORDER BY position",
                       (session_id,)).fetchall()
    for r in rows:
        if r["card_id"] == freed_card_id:
            continue
        con.execute("SAVEPOINT promote")
        try:
            con.execute("INSERT INTO booking(session_id,card_id,booked_at,status)"
                        " VALUES (?,?,?,'booked')",
                        (session_id, r["card_id"],
                         datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        except sqlite3.IntegrityError:
            con.execute("ROLLBACK TO promote")
            con.execute("RELEASE promote")
            continue
        con.execute("UPDATE waitlist SET status='promoted' WHERE waitlist_id=?",
                    (r["waitlist_id"],))
        con.execute("RELEASE promote")
        return r["card_id"]
    return None


@app.route("/members")
def members():
    q = (request.args.get("q") or "").strip()
    if q:
        rows = dbm.query("""
            SELECT m.member_id, m.full_name, m.email, m.status, m.join_date,
                   (SELECT COUNT(*) FROM membership_card c WHERE c.member_id=m.member_id) AS cards,
                   (SELECT COUNT(*) FROM booking b JOIN membership_card c ON c.card_id=b.card_id
                     WHERE c.member_id=m.member_id AND b.status='booked') AS open_bookings
            FROM member m
            WHERE m.full_name LIKE ? OR m.email LIKE ?
            ORDER BY m.member_id LIMIT 100
        """, (f"%{q}%", f"%{q}%"))
    else:
        rows = dbm.query("""
            SELECT m.member_id, m.full_name, m.email, m.status, m.join_date,
                   (SELECT COUNT(*) FROM membership_card c WHERE c.member_id=m.member_id) AS cards,
                   (SELECT COUNT(*) FROM booking b JOIN membership_card c ON c.card_id=b.card_id
                     WHERE c.member_id=m.member_id AND b.status='booked') AS open_bookings
            FROM member m ORDER BY m.member_id LIMIT 100
        """)
    return render_template("members.html", rows=rows, q=q, active="members")


@app.route("/members/<int:member_id>")
def member_detail(member_id):
    m = dbm.query("SELECT * FROM member WHERE member_id=?", (member_id,), one=True)
    if m is None:
        return "Member not found", 404
    cards = dbm.query("""
        SELECT c.*, p.plan_name, p.class_credits
        FROM membership_card c JOIN membership_plan p ON p.plan_id=c.plan_id
        WHERE c.member_id=? ORDER BY c.start_date DESC""", (member_id,))
    booking_sql = """
        SELECT b.booking_id, b.status, b.booked_at, b.penalty_fee,
               s.session_date, s.start_time, t.type_name, co.full_name AS coach,
               (SELECT COUNT(*) FROM checkin k WHERE k.booking_id=b.booking_id) AS checked_in
        FROM booking b
        JOIN membership_card c ON c.card_id=b.card_id
        JOIN class_session s   ON s.session_id=b.session_id
        JOIN class_type t      ON t.type_id=s.type_id
        JOIN coach co          ON co.coach_id=s.coach_id
        WHERE c.member_id=? AND {cond}
        ORDER BY s.session_date {order}, s.start_time {order} LIMIT 30"""
    today = today_str()
    upcoming = dbm.query(booking_sql.format(cond="s.session_date >= ?", order="ASC"),
                         (member_id, today))
    past = dbm.query(booking_sql.format(cond="s.session_date < ?", order="DESC"),
                     (member_id, today))
    return render_template("member.html", m=m, cards=cards, upcoming=upcoming,
                           past=past, today=today, active="members")


@app.route("/coaches")
def coaches():
    if g.role == "coach" and session.get("coach_id"):
        return redirect(url_for("coach_detail", coach_id=session["coach_id"]))
    rows = dbm.query("""
        SELECT co.coach_id, co.full_name, co.email, co.hire_date,
               GROUP_CONCAT(t.type_name, ', ') AS types,
               (SELECT COUNT(*) FROM class_session s WHERE s.coach_id=co.coach_id
                 AND s.session_date >= date('now')) AS upcoming
        FROM coach co
        LEFT JOIN coach_qualification q ON q.coach_id=co.coach_id
        LEFT JOIN class_type t          ON t.type_id=q.type_id
        WHERE co.status = 'active'
        GROUP BY co.coach_id ORDER BY co.coach_id""")
    return render_template("coaches.html", rows=rows, active="coaches")


@app.route("/coach/<int:coach_id>")
def coach_detail(coach_id):
    c = dbm.query("SELECT * FROM coach WHERE coach_id=?", (coach_id,), one=True)
    if c is None:
        return "Coach not found", 404
    rows = dbm.query("""
        SELECT session_date, start_time, end_time, type_name, room_name
        FROM v_coach_timetable WHERE coach_id=?
        ORDER BY session_date, start_time LIMIT 60""", (coach_id,))
    return render_template("coach.html", c=c, rows=rows, active="coaches")


@app.route("/desk")
def desk():
    day = request.args.get("day") or today_str()
    rows = dbm.query("""
        SELECT b.booking_id, m.full_name, t.type_name, s.start_time, r.room_name,
               b.status,
               (SELECT COUNT(*) FROM checkin k WHERE k.booking_id=b.booking_id) AS checked_in,
               (datetime(s.session_date || ' ' || s.start_time)
                <= datetime('now','localtime','-15 minutes')) AS can_noshow
        FROM booking b
        JOIN class_session s   ON s.session_id=b.session_id
        JOIN class_type t      ON t.type_id=s.type_id
        JOIN room r            ON r.room_id=s.room_id
        JOIN membership_card c ON c.card_id=b.card_id
        JOIN member m          ON m.member_id=c.member_id
        WHERE s.session_date=? AND b.status IN ('booked','attended','no_show')
        ORDER BY s.start_time, m.full_name LIMIT 600""", (day,))
    return render_template("desk.html", rows=rows, day=day, active="desk")


@app.route("/noshow", methods=["POST"])
def noshow():
    """Mark a member who never turned up. Only allowed after start + 15 min."""
    booking_id = request.form.get("booking_id", type=int)
    day = request.form.get("day") or today_str()

    def do(con):
        row = con.execute("""
            SELECT b.status, s.session_date, s.start_time
            FROM booking b JOIN class_session s ON s.session_id=b.session_id
            WHERE b.booking_id=?""", (booking_id,)).fetchone()
        if row is None or row["status"] != "booked":
            raise ValueError("Only a confirmed booking can be marked as a no-show.")
        start = datetime.fromisoformat(f"{row['session_date']}T{row['start_time']}:00")
        if datetime.now() < start + timedelta(minutes=15):
            raise ValueError("Too early — wait until 15 minutes after the class starts.")
        # the credit is deliberately NOT refunded: the seat was held
        con.execute("UPDATE booking SET status='no_show' WHERE booking_id=?", (booking_id,))

    try:
        dbm.write_transaction(do)
        flash("Marked as no-show. The credit is not refunded.", "ok")
    except (ValueError, sqlite3.IntegrityError) as e:
        flash(str(e), "err")
    return redirect(url_for("desk", day=day))


@app.route("/checkin", methods=["POST"])
def checkin():
    booking_id = request.form.get("booking_id", type=int)
    turnstile = request.form.get("turnstile_id", 1, type=int)
    day = request.form.get("day") or today_str()

    def do(con):
        con.execute("INSERT INTO checkin(booking_id,checkin_time,turnstile_id) VALUES (?,?,?)",
                    (booking_id, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), turnstile))
        con.execute("UPDATE booking SET status='attended' WHERE booking_id=?", (booking_id,))

    try:
        dbm.write_transaction(do)
        flash("Checked in.", "ok")
    except (ValueError, sqlite3.IntegrityError) as e:
        flash(str(e), "err")
    return redirect(url_for("desk", day=day))


# --------------------------------------------------- scheduling and approval
@app.route("/request", methods=["GET", "POST"])
def request_class():
    """A coach proposes a class; it waits in 'pending' until a manager decides."""
    coach_id = session.get("coach_id")
    if not coach_id:
        flash("Only a coach can request a class.", "err")
        return redirect(url_for("coaches"))

    if request.method == "POST":
        f = request.form
        def do(con):
            con.execute("""
                INSERT INTO class_session(type_id, coach_id, room_id, session_date,
                                          start_time, end_time, capacity, status,
                                          requested_at)
                VALUES (?,?,?,?,?,?,?,'pending', datetime('now'))""",
                (f.get("type_id", type=int), coach_id, f.get("room_id", type=int),
                 f.get("session_date"), f.get("start_time"), f.get("end_time"),
                 f.get("capacity", type=int, default=10)))
        try:
            dbm.write_transaction(do)
            flash("Request submitted — waiting for manager approval.", "ok")
        except sqlite3.IntegrityError as exc:
            flash(str(exc), "err")
        return redirect(url_for("request_class"))

    # only the class types this coach is certified for
    types = dbm.query("""
        SELECT t.type_id, t.type_name, t.default_capacity, t.credit_cost
        FROM class_type t
        JOIN coach_qualification q ON q.type_id = t.type_id
        WHERE q.coach_id = ?
        ORDER BY t.type_name""", (coach_id,))
    rooms = dbm.query("SELECT room_id, room_name, capacity FROM room ORDER BY room_name")
    mine = dbm.query("""
        SELECT s.session_id, s.session_date, s.start_time, s.end_time, s.capacity,
               s.status, s.requested_at, s.review_note, t.type_name, r.room_name
        FROM class_session s
        JOIN class_type t ON t.type_id = s.type_id
        JOIN room r       ON r.room_id = s.room_id
        WHERE s.coach_id = ?
          AND s.requested_at IS NOT NULL          -- only classes this coach submitted
        ORDER BY s.session_date DESC, s.start_time LIMIT 40""", (coach_id,))
    return render_template("request.html", types=types, rooms=rooms, mine=mine,
                           today=today_str(), active="request")


@app.route("/approve/<int:session_id>", methods=["POST"])
def approve(session_id):
    def do(con):
        cur = con.execute("""
            UPDATE class_session SET status='scheduled', reviewed_at=datetime('now')
            WHERE session_id=? AND status='pending'""", (session_id,))
        if cur.rowcount == 0:
            raise ValueError("That request is no longer pending.")
    try:
        dbm.write_transaction(do)
        flash("Class approved — it is now on the timetable.", "ok")
    except ValueError as exc:
        flash(str(exc), "err")
    return redirect(url_for("index"))


@app.route("/reject/<int:session_id>", methods=["POST"])
def reject(session_id):
    note = (request.form.get("review_note") or "").strip() or None
    def do(con):
        cur = con.execute("""
            UPDATE class_session SET status='cancelled', reviewed_at=datetime('now'),
                                    review_note=?
            WHERE session_id=? AND status='pending'""", (note, session_id))
        if cur.rowcount == 0:
            raise ValueError("That request is no longer pending.")
    try:
        dbm.write_transaction(do)
        flash("Request rejected.", "ok")
    except ValueError as exc:
        flash(str(exc), "err")
    return redirect(url_for("index"))


# ---------------------------------------------------------------- demo reset
@app.route("/reset", methods=["POST"])
def reset_data():
    """Manager only: restore the database to its pristine seed copy."""
    try:
        dbm.reset_to_seed()
        flash("Demo data restored to its initial state.", "ok")
    except Exception as exc:                       # noqa: BLE001
        flash(f"Reset failed: {exc}", "err")
    return redirect(url_for("index"))


# ---------------------------------------------------------------- JSON API
@app.get("/api/sessions")
def api_sessions():
    day = request.args.get("day") or today_str()
    return jsonify(sessions_for(day))


@app.get("/api/stats")
def api_stats():
    rows = dbm.query("""
        SELECT s.session_date AS day,
               COUNT(b.booking_id) AS booked,
               COUNT(DISTINCT s.session_id) AS sessions
        FROM class_session s
        LEFT JOIN booking b ON b.session_id=s.session_id AND b.status='booked'
        WHERE s.session_date BETWEEN date('now','-6 day') AND date('now')
        GROUP BY s.session_date ORDER BY s.session_date""")
    return jsonify([dict(r) for r in rows])


@app.get("/api/waitlist/<int:session_id>")
def api_waitlist(session_id):
    rows = dbm.query("SELECT position, joined_at FROM v_waitlist_queue"
                     " WHERE session_id=? ORDER BY position", (session_id,))
    return jsonify([dict(r) for r in rows])


if __name__ == "__main__":
    if not os.path.exists(dbm.DB_PATH):
        sys.exit("gymbook.db not found - run: python3 db/generate_data.py")
    app.run(host="127.0.0.1", port=5055, debug=False)
