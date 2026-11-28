-- =============================================================
-- GymBook - Gym Membership and Class-Booking Database
-- DSC5003 Group Project (Track 1)
-- Target DBMS: SQLite 3.35+ (DDL is portable to PostgreSQL:
--   see docs/portability.md for the few type/syntax differences)
-- =============================================================
PRAGMA foreign_keys = ON;

-- -------------------------------------------------------------
-- 1. Member and membership management
-- -------------------------------------------------------------
CREATE TABLE member (
    member_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name     TEXT    NOT NULL,
    email         TEXT    NOT NULL UNIQUE,
    phone         TEXT,
    join_date     TEXT    NOT NULL,
    status        TEXT    NOT NULL DEFAULT 'active'
                  CHECK (status IN ('active','frozen','cancelled')),
    CHECK (join_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]')
);

CREATE TABLE membership_plan (
    plan_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_name      TEXT    NOT NULL UNIQUE,
    duration_days  INTEGER NOT NULL CHECK (duration_days > 0),
    price          REAL    NOT NULL CHECK (price >= 0),
    class_credits  INTEGER NOT NULL CHECK (class_credits >= 0)  -- 0 = unlimited
);

-- A membership card is a *time interval* during which a member may book.
CREATE TABLE membership_card (
    card_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    member_id         INTEGER NOT NULL REFERENCES member(member_id) ON DELETE CASCADE,
    plan_id           INTEGER NOT NULL REFERENCES membership_plan(plan_id),
    start_date        TEXT    NOT NULL,
    end_date          TEXT    NOT NULL,
    credits_remaining INTEGER NOT NULL CHECK (credits_remaining >= 0),
    status            TEXT    NOT NULL DEFAULT 'active'
                      CHECK (status IN ('active','frozen','expired','cancelled')),
    CHECK (end_date > start_date)
);

-- -------------------------------------------------------------
-- 2. Coach and scheduling
-- -------------------------------------------------------------
CREATE TABLE coach (
    coach_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name  TEXT NOT NULL,
    email      TEXT NOT NULL UNIQUE,
    hire_date  TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'active'
               CHECK (status IN ('active','left'))
);

CREATE TABLE class_type (
    type_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    type_name          TEXT    NOT NULL UNIQUE,
    duration_min       INTEGER NOT NULL CHECK (duration_min > 0),
    default_capacity   INTEGER NOT NULL CHECK (default_capacity > 0),
    credit_cost        INTEGER NOT NULL DEFAULT 1 CHECK (credit_cost >= 0)
);

-- M:N between coach and the class types they are certified to teach.
CREATE TABLE coach_qualification (
    coach_id      INTEGER NOT NULL REFERENCES coach(coach_id) ON DELETE CASCADE,
    type_id       INTEGER NOT NULL REFERENCES class_type(type_id) ON DELETE CASCADE,
    certified_on  TEXT    NOT NULL,
    PRIMARY KEY (coach_id, type_id)
);

CREATE TABLE room (
    room_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    room_name  TEXT    NOT NULL UNIQUE,
    capacity   INTEGER NOT NULL CHECK (capacity > 0)
);

CREATE TABLE class_session (
    session_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    type_id       INTEGER NOT NULL REFERENCES class_type(type_id),
    coach_id      INTEGER NOT NULL REFERENCES coach(coach_id),
    room_id       INTEGER NOT NULL REFERENCES room(room_id),
    session_date  TEXT    NOT NULL,
    start_time    TEXT    NOT NULL,          -- 'HH:MM'
    end_time      TEXT    NOT NULL,
    capacity      INTEGER NOT NULL CHECK (capacity > 0),
    status        TEXT    NOT NULL DEFAULT 'scheduled'
                  CHECK (status IN ('pending','scheduled','cancelled','completed')),
    /* a class proposed by a coach waits in 'pending' until a manager approves it */
    requested_at  TEXT,
    reviewed_at   TEXT,
    review_note   TEXT,
    CHECK (end_time > start_time)
);

-- -------------------------------------------------------------
-- 3. Booking, waitlist and check-in
-- -------------------------------------------------------------
CREATE TABLE booking (
    booking_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   INTEGER NOT NULL REFERENCES class_session(session_id) ON DELETE CASCADE,
    card_id      INTEGER NOT NULL REFERENCES membership_card(card_id) ON DELETE CASCADE,
    booked_at    TEXT    NOT NULL,
    status       TEXT    NOT NULL DEFAULT 'booked'
                 CHECK (status IN ('booked','cancelled','attended','no_show')),
    cancelled_at TEXT,
    penalty_fee  REAL    NOT NULL DEFAULT 0 CHECK (penalty_fee >= 0)
);

CREATE TABLE waitlist (
    waitlist_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   INTEGER NOT NULL REFERENCES class_session(session_id) ON DELETE CASCADE,
    card_id      INTEGER NOT NULL REFERENCES membership_card(card_id) ON DELETE CASCADE,
    joined_at    TEXT    NOT NULL,
    position     INTEGER NOT NULL CHECK (position > 0),
    status       TEXT    NOT NULL DEFAULT 'waiting'
                 CHECK (status IN ('waiting','promoted','expired','cancelled'))
);

CREATE TABLE turnstile (
    turnstile_id INTEGER PRIMARY KEY AUTOINCREMENT,
    location     TEXT NOT NULL UNIQUE
);

CREATE TABLE checkin (
    checkin_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    booking_id   INTEGER NOT NULL UNIQUE REFERENCES booking(booking_id) ON DELETE CASCADE,
    checkin_time TEXT    NOT NULL,
    turnstile_id INTEGER NOT NULL REFERENCES turnstile(turnstile_id)
);

-- =============================================================
-- Indexes (hot access paths)
-- =============================================================
CREATE INDEX idx_card_member          ON membership_card(member_id, status);
CREATE INDEX idx_card_period          ON membership_card(member_id, start_date, end_date);
CREATE INDEX idx_session_date         ON class_session(session_date, status);
CREATE INDEX idx_session_coach        ON class_session(coach_id, session_date);
CREATE INDEX idx_session_room         ON class_session(room_id, session_date);
CREATE INDEX idx_booking_session      ON booking(session_id, status);
CREATE INDEX idx_booking_card         ON booking(card_id, booked_at);
CREATE INDEX idx_waitlist_queue       ON waitlist(session_id, status, position);
CREATE INDEX idx_checkin_time         ON checkin(checkin_time);

-- A member may hold at most one *active* booking per session.
CREATE UNIQUE INDEX uq_booking_active
    ON booking(session_id, card_id) WHERE status = 'booked';
-- A member may stand in at most one waitlist entry per session.
CREATE UNIQUE INDEX uq_waitlist_active
    ON waitlist(session_id, card_id) WHERE status = 'waiting';

-- =============================================================
-- Views
-- =============================================================
CREATE VIEW v_active_card AS
SELECT c.card_id, c.member_id, m.full_name, m.email,
       p.plan_name, c.start_date, c.end_date, c.credits_remaining
FROM membership_card c
JOIN member m          ON m.member_id = c.member_id
JOIN membership_plan p ON p.plan_id  = c.plan_id
WHERE c.status = 'active'
  AND date('now','localtime') BETWEEN date(c.start_date) AND date(c.end_date);

-- Seats left per session: derived data, deliberately not stored.
CREATE VIEW v_session_availability AS
SELECT s.session_id, s.session_date, s.start_time, s.end_time,
       t.type_name, co.full_name AS coach, r.room_name,
       s.capacity,
       COUNT(b.booking_id) AS booked,
       s.capacity - COUNT(b.booking_id) AS seats_left
FROM class_session s
JOIN class_type t ON t.type_id   = s.type_id
JOIN coach co     ON co.coach_id = s.coach_id
JOIN room r       ON r.room_id   = s.room_id
LEFT JOIN booking b
       ON b.session_id = s.session_id AND b.status = 'booked'
WHERE s.status = 'scheduled'
GROUP BY s.session_id;

CREATE VIEW v_coach_timetable AS
SELECT co.coach_id, co.full_name AS coach,
       s.session_date, s.start_time, s.end_time,
       t.type_name, r.room_name
FROM class_session s
JOIN coach co      ON co.coach_id = s.coach_id
JOIN class_type t  ON t.type_id   = s.type_id
JOIN room r        ON r.room_id   = s.room_id
WHERE s.status = 'scheduled'
ORDER BY s.session_date, s.start_time;

CREATE VIEW v_waitlist_queue AS
SELECT w.session_id, w.waitlist_id, w.position, w.joined_at,
       m.full_name, p.plan_name
FROM waitlist w
JOIN membership_card c ON c.card_id  = w.card_id
JOIN member m          ON m.member_id = c.member_id
JOIN membership_plan p ON p.plan_id   = c.plan_id
WHERE w.status = 'waiting'
ORDER BY w.session_id, w.position;

-- =============================================================
-- Triggers: invariants that must hold regardless of the client
-- =============================================================

-- T1. A member may not hold two overlapping membership cards.
CREATE TRIGGER trg_card_no_overlap_ins
BEFORE INSERT ON membership_card
WHEN NEW.status = 'active'
BEGIN
    SELECT RAISE(ABORT, 'membership card overlaps an existing card')
    WHERE EXISTS (
        SELECT 1 FROM membership_card c
        WHERE c.member_id = NEW.member_id
          AND c.status    = 'active'
          AND date(NEW.start_date) <= date(c.end_date)
          AND date(NEW.end_date)   >= date(c.start_date)
    );
END;

CREATE TRIGGER trg_card_no_overlap_upd
BEFORE UPDATE OF start_date, end_date, status, member_id ON membership_card
WHEN NEW.status = 'active'
BEGIN
    SELECT RAISE(ABORT, 'membership card overlaps an existing card')
    WHERE EXISTS (
        SELECT 1 FROM membership_card c
        WHERE c.member_id = NEW.member_id
          AND c.card_id  <> NEW.card_id
          AND c.status    = 'active'
          AND date(NEW.start_date) <= date(c.end_date)
          AND date(NEW.end_date)   >= date(c.start_date)
    );
END;

-- T2. A coach may only be scheduled for a type they are certified for.
CREATE TRIGGER trg_session_coach_qualified
BEFORE INSERT ON class_session
BEGIN
    SELECT RAISE(ABORT, 'coach is not certified for this class type')
    WHERE NOT EXISTS (
        SELECT 1 FROM coach_qualification q
        WHERE q.coach_id = NEW.coach_id AND q.type_id = NEW.type_id
    );
END;

-- T3. A coach cannot teach two overlapping sessions.
CREATE TRIGGER trg_session_coach_conflict
BEFORE INSERT ON class_session
BEGIN
    SELECT RAISE(ABORT, 'coach is already booked in an overlapping session')
    WHERE EXISTS (
        SELECT 1 FROM class_session s
        WHERE s.coach_id     = NEW.coach_id
          AND s.session_date = NEW.session_date
          AND s.status      <> 'cancelled'
          AND NEW.start_time < s.end_time
          AND NEW.end_time   > s.start_time
    );
END;

-- T4. A room cannot host two overlapping sessions.
CREATE TRIGGER trg_session_room_conflict
BEFORE INSERT ON class_session
BEGIN
    SELECT RAISE(ABORT, 'room is already booked in an overlapping session')
    WHERE EXISTS (
        SELECT 1 FROM class_session s
        WHERE s.room_id      = NEW.room_id
          AND s.session_date = NEW.session_date
          AND s.status      <> 'cancelled'
          AND NEW.start_time < s.end_time
          AND NEW.end_time   > s.start_time
    );
END;

-- T5. A session may not exceed the physical capacity of its room.
CREATE TRIGGER trg_session_capacity_room
BEFORE INSERT ON class_session
BEGIN
    SELECT RAISE(ABORT, 'session capacity exceeds room capacity')
    WHERE NEW.capacity > (SELECT capacity FROM room WHERE room_id = NEW.room_id);
END;

-- T6. A booking is only valid if the card covers the session date.
CREATE TRIGGER trg_booking_card_valid
BEFORE INSERT ON booking
WHEN NEW.status = 'booked'
BEGIN
    SELECT RAISE(ABORT, 'membership card is not valid on the session date')
    WHERE NOT EXISTS (
        SELECT 1
        FROM membership_card c
        JOIN class_session s ON s.session_id = NEW.session_id
        WHERE c.card_id  = NEW.card_id
          AND c.status   = 'active'
          AND date(s.session_date) BETWEEN date(c.start_date) AND date(c.end_date)
    );

    SELECT RAISE(ABORT, 'no class credits remaining on this card')
    WHERE EXISTS (
        SELECT 1 FROM membership_card c
        WHERE c.card_id = NEW.card_id
          AND c.credits_remaining = 0
          AND (SELECT class_credits FROM membership_plan p WHERE p.plan_id = c.plan_id) > 0
    );
END;

-- T7. Never oversell: the (capacity+1)-th confirmed booking is rejected.
CREATE TRIGGER trg_booking_no_oversell
BEFORE INSERT ON booking
WHEN NEW.status = 'booked'
BEGIN
    SELECT RAISE(ABORT, 'class session is full')
    WHERE (SELECT COUNT(*) FROM booking b
           WHERE b.session_id = NEW.session_id AND b.status = 'booked')
          >= (SELECT capacity FROM class_session WHERE session_id = NEW.session_id);
END;

-- T8. Consume one credit when a booking is confirmed.
CREATE TRIGGER trg_booking_consume_credit
AFTER INSERT ON booking
WHEN NEW.status = 'booked'
BEGIN
    UPDATE membership_card
       SET credits_remaining = credits_remaining - 1
     WHERE card_id = NEW.card_id
       AND credits_remaining > 0
       AND (SELECT class_credits FROM membership_plan p
             WHERE p.plan_id = (SELECT plan_id FROM membership_card
                                 WHERE card_id = NEW.card_id)) > 0;
END;

-- T9. Return the credit when a booking is cancelled.
CREATE TRIGGER trg_booking_refund_credit
AFTER UPDATE OF status ON booking
WHEN OLD.status = 'booked' AND NEW.status = 'cancelled'
BEGIN
    UPDATE membership_card
       SET credits_remaining = credits_remaining + 1
     WHERE card_id = OLD.card_id
       AND (SELECT class_credits FROM membership_plan p
             WHERE p.plan_id = (SELECT plan_id FROM membership_card
                                 WHERE card_id = OLD.card_id)) > 0;
END;

-- T10. Check-in only for a live booking, and only on the session date.
CREATE TRIGGER trg_checkin_valid
BEFORE INSERT ON checkin
BEGIN
    SELECT RAISE(ABORT, 'check-in requires a confirmed booking')
    WHERE NOT EXISTS (
        SELECT 1 FROM booking b
        WHERE b.booking_id = NEW.booking_id AND b.status = 'booked'
    );

    SELECT RAISE(ABORT, 'check-in date does not match the session date')
    WHERE NOT EXISTS (
        SELECT 1
        FROM booking b
        JOIN class_session s ON s.session_id = b.session_id
        WHERE b.booking_id = NEW.booking_id
          AND date(NEW.checkin_time) = date(s.session_date)
    );
END;
