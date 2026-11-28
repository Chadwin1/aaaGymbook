#!/usr/bin/env python3
"""Generates the ER diagram (report/figures/er.svg)."""
import os

W = 1200
H = 670
BOX_W = 250

ENTITIES = {
    "member": (30, 30, [
        ("member_id", "INTEGER", "PK"), ("full_name", "TEXT", ""),
        ("email", "TEXT", "UQ"), ("phone", "TEXT", ""),
        ("join_date", "DATE", ""), ("status", "TEXT", "")]),
    "membership_plan": (30, 240, [
        ("plan_id", "INTEGER", "PK"), ("plan_name", "TEXT", "UQ"),
        ("duration_days", "INTEGER", ""), ("price", "REAL", ""),
        ("class_credits", "INTEGER", "")]),
    "membership_card": (330, 30, [
        ("card_id", "INTEGER", "PK"), ("member_id", "INTEGER", "FK"),
        ("plan_id", "INTEGER", "FK"), ("start_date", "DATE", ""),
        ("end_date", "DATE", ""), ("credits_remaining", "INTEGER", ""),
        ("status", "TEXT", "")]),
    "room": (930, 410, [
        ("room_id", "INTEGER", "PK"), ("room_name", "TEXT", "UQ"),
        ("capacity", "INTEGER", "")]),
    "booking": (330, 270, [
        ("booking_id", "INTEGER", "PK"), ("session_id", "INTEGER", "FK"),
        ("card_id", "INTEGER", "FK"), ("booked_at", "DATETIME", ""),
        ("status", "TEXT", ""), ("cancelled_at", "DATETIME", ""),
        ("penalty_fee", "REAL", "")]),
    "waitlist": (630, 330, [
        ("waitlist_id", "INTEGER", "PK"), ("session_id", "INTEGER", "FK"),
        ("card_id", "INTEGER", "FK"), ("joined_at", "DATETIME", ""),
        ("position", "INTEGER", ""), ("status", "TEXT", "")]),
    "coach_qualification": (930, 552, [
        ("coach_id", "INTEGER", "PK,FK"), ("type_id", "INTEGER", "PK,FK"),
        ("certified_on", "DATE", "")]),
    "class_session": (630, 30, [
        ("session_id", "INTEGER", "PK"), ("type_id", "INTEGER", "FK"),
        ("coach_id", "INTEGER", "FK"), ("room_id", "INTEGER", "FK"),
        ("session_date", "DATE", ""), ("start_time", "TIME", ""),
        ("end_time", "TIME", ""), ("capacity", "INTEGER", ""),
        ("status", "TEXT", ""), ("requested_at", "DATETIME", ""),
        ("reviewed_at", "DATETIME", ""), ("review_note", "TEXT", "")]),
    "coach": (930, 30, [
        ("coach_id", "INTEGER", "PK"), ("full_name", "TEXT", ""),
        ("email", "TEXT", "UQ"), ("hire_date", "DATE", ""),
        ("status", "TEXT", "")]),
    "class_type": (930, 225, [
        ("type_id", "INTEGER", "PK"), ("type_name", "TEXT", "UQ"),
        ("duration_min", "INTEGER", ""), ("default_capacity", "INTEGER", ""),
        ("credit_cost", "INTEGER", "")]),
    "checkin": (330, 500, [
        ("checkin_id", "INTEGER", "PK"), ("booking_id", "INTEGER", "FK,UQ"),
        ("checkin_time", "DATETIME", ""), ("turnstile_id", "INTEGER", "FK")]),
    "turnstile": (30, 450, [
        ("turnstile_id", "INTEGER", "PK"), ("location", "TEXT", "UQ")]),
}

# (child, parent, label)
LINKS = [
    ("membership_card", "member", "1:N"),
    ("membership_card", "membership_plan", "1:N"),
    ("booking", "membership_card", "1:N"),
    ("booking", "class_session", "1:N"),
    ("waitlist", "membership_card", "1:N"),
    ("waitlist", "class_session", "1:N"),
    ("class_session", "coach", "1:N"),
    ("class_session", "class_type", "1:N"),
    ("class_session", "room", "1:N"),
    ("coach_qualification", "coach", "M:N"),
    ("coach_qualification", "class_type", "M:N"),
    ("checkin", "booking", "1:1"),
    ("checkin", "turnstile", "1:N"),
]


def header_h():
    return 30


def box_h(name):
    return header_h() + 17 * len(ENTITIES[name][2]) + 10


def center(name):
    x, y, attrs = ENTITIES[name]
    return x + BOX_W / 2, y + box_h(name) / 2


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build():
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="100%" '
           f'font-family="-apple-system,Segoe UI,Helvetica,Arial,sans-serif">',
           f'<rect width="{W}" height="{H}" fill="#ffffff"/>']

    # links first, so boxes cover their ends
    for child, parent, card in LINKS:
        x1, y1 = center(child)
        x2, y2 = center(parent)
        parent_side, child_side = card.split(":")
        out.append(f'<line x1="{x1:.0f}" y1="{y1:.0f}" x2="{x2:.0f}" y2="{y2:.0f}" '
                   f'stroke="#94a3b8" stroke-width="1.4"/>')
        out.append(f'<text x="{x2 + (x1-x2)*0.20:.0f}" y="{y2 + (y1-y2)*0.20 - 6:.0f}" '
                   f'font-size="11" fill="#334155" stroke="#ffffff" stroke-width="3" '
                   f'paint-order="stroke">{parent_side}</text>')
        out.append(f'<text x="{x1 + (x2-x1)*0.20:.0f}" y="{y1 + (y2-y1)*0.20 - 6:.0f}" '
                   f'font-size="11" fill="#334155" stroke="#ffffff" stroke-width="3" '
                   f'paint-order="stroke">{child_side}</text>')

    for name, (x, y, attrs) in ENTITIES.items():
        h = box_h(name)
        out.append(f'<g><rect x="{x}" y="{y}" width="{BOX_W}" height="{h}" rx="8" '
                   f'fill="#ffffff" stroke="#cbd5e1"/>')
        out.append(f'<rect x="{x}" y="{y}" width="{BOX_W}" height="{header_h()}" rx="8" '
                   f'fill="#eef2ff"/>')
        out.append(f'<rect x="{x}" y="{y + header_h() - 8}" width="{BOX_W}" height="8" '
                   f'fill="#eef2ff"/>')
        out.append(f'<text x="{x + 12}" y="{y + 20}" font-size="13.5" font-weight="600" '
                   f'fill="#312e81">{name}</text>')
        for i, (a, t, k) in enumerate(attrs):
            yy = y + header_h() + 14 + i * 17
            deco = ' text-decoration="underline"' if "PK" in k else ""
            weight = "600" if k else "400"
            out.append(f'<text x="{x + 12}" y="{yy}" font-size="11" fill="#334155" '
                       f'font-weight="{weight}"{deco}>{esc(a)}</text>')
            out.append(f'<text x="{x + BOX_W - 12}" y="{yy}" font-size="10" fill="#94a3b8" '
                       f'text-anchor="end">{esc(t)}{"  " + k if k else ""}</text>')
        out.append('</g>')

    # legend
    out.append('<g><rect x="60" y="1000" width="14" height="10" fill="#eef2ff" stroke="#cbd5e1"/>'
               '<text x="82" y="1009" font-size="11" fill="#475569">entity'
               '</text></g>')
    out.append('<text x="150" y="1009" font-size="11" fill="#475569">PK = primary key, '
               'FK = foreign key, UQ = unique.  1:N / M:N mark the cardinality of the '
               'relationship.</text>')
    out.append('</svg>')
    return "\n".join(out)


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    out = os.path.join(here, "..", "report", "figures", "er.svg")
    open(out, "w", encoding="utf-8").write(build())
    print("written:", os.path.abspath(out))
