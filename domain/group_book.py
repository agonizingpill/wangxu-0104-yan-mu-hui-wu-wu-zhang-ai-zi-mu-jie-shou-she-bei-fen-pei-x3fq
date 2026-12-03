"""Protect participant permission, queued needs and same-session request identity."""
from runtime.errors import BusinessError

from domain.equipment_desk import MODES
from domain.event_map import operational, session
from domain.input import boolean, choice, code, integer, require_row, rows, transition, value


def group(conn, key):
    record = require_row(conn.execute(
        "SELECT * FROM caption_groups WHERE code=?", (key,),
    ).fetchone(), "Caption participant group not found")
    record["needs"] = [dict(item) for item in conn.execute(
        "SELECT language,mode FROM group_needs WHERE group_code=? ORDER BY language,mode", (key,),
    )]
    return record


def enroll(conn, data):
    identifier = code(data, "code")
    label = value(data, "label", minimum=2)
    members = integer(data, "members", minimum=1, maximum=40)
    consent = boolean(data, "consent")
    requests = rows(data, "needs", 8)
    if any(not isinstance(item,dict) for item in requests):
        raise BusinessError("Each need requires language and receiver mode", 400)
    needs = {(value(item,"language",minimum=2,maximum=12),choice(item,"mode",MODES)) for item in requests}
    if len(needs) != len(requests):
        raise BusinessError("A group cannot have duplicate language and receiver needs")
    conn.execute("INSERT INTO caption_groups(code,label,members,consent) VALUES(?,?,?,?)",
                 (identifier,label,members,consent))
    conn.executemany(
        "INSERT INTO group_needs(group_code,language,mode) VALUES(?,?,?)",
        [(identifier,lang,mode) for lang,mode in sorted(needs)],
    )
    transition(conn, identifier, "group-enrolled", str(members))
    return group(conn, identifier)


def change_consent(conn, data):
    record = group(conn, code(data, "group"))
    requested = boolean(data, "consent")
    if requested == bool(record["consent"]):
        return record
    conn.execute(
        "UPDATE caption_groups SET consent=?,version=version+1 WHERE code=?",
        (requested,record["code"]),
    )
    if not requested:
        withdrawn = conn.execute(
            "UPDATE caption_requests SET state='withdrawn' WHERE group_code=? AND state='waiting'",
            (record["code"],),
        ).rowcount
        transition(conn, record["code"], "consent-withdrawn", str(withdrawn))
    else:
        transition(conn, record["code"], "consent-enabled", "new reservations only")
    return group(conn, record["code"])


def item(conn, key):
    return require_row(conn.execute(
        "SELECT * FROM caption_requests WHERE code=?", (key,),
    ).fetchone(), "Caption receiver request not found")


def record(conn, data):
    identifier = code(data, "code")
    point = session(conn, code(data, "session"))
    operational(point)
    family = group(conn, code(data, "group"))
    if not family["consent"]:
        raise BusinessError("Group has opted out of portable caption receiver allocation")
    language = value(data, "language", minimum=2, maximum=12)
    mode = choice(data, "mode", MODES)
    if {"language":language,"mode":mode} not in family["needs"]:
        raise BusinessError("Request needs an opted-in language and receiver type")
    needed = integer(data, "needed", minimum=1, maximum=40)
    asked = integer(data, "asked")
    priority = integer(data, "priority", maximum=3)
    if needed > family["members"]:
        raise BusinessError("Group cannot reserve more devices than declared participants")
    if asked > point["starts"]:
        raise BusinessError("Desk request cannot first appear after the session starts")
    conn.execute(
        """
        INSERT INTO caption_requests(code,session,group_code,asked,needed,priority,language,mode)
        VALUES(?,?,?,?,?,?,?,?)
        """, (identifier,point["code"],family["code"],asked,needed,priority,language,mode),
    )
    transition(conn,identifier,"queued",point["code"])
    return item(conn,identifier)


def ensure_waiting(conn, current):
    if current["state"] != "waiting":
        raise BusinessError("Receiver allocation needs an active waiting request")
    family = group(conn,current["group_code"])
    if not family["consent"]:
        raise BusinessError("Group permission is no longer valid")
    point = session(conn,current["session"])
    operational(point)
    return family,point


def queue(conn, data):
    point = session(conn,code(data,"session"))
    requests = [dict(row) for row in conn.execute(
        """
        SELECT r.code,r.asked,r.needed,r.priority,r.language,r.mode,r.state
        FROM caption_requests r JOIN caption_groups g ON g.code=r.group_code
        WHERE r.session=? AND g.consent=1 AND r.state='waiting'
        ORDER BY r.priority DESC,r.asked,r.code
        """, (point["code"],),
    )]
    return {"session": point["code"], "queue": requests}


def withdraw(conn, data):
    current = item(conn,code(data,"request"))
    if current["state"] != "waiting":
        raise BusinessError("Cancel reserved receivers at the collection desk first")
    conn.execute("UPDATE caption_requests SET state='withdrawn' WHERE code=?",(current["code"],))
    transition(conn,current["code"],"withdrawn","group request")
    return item(conn,current["code"])


def oldest_compatible(conn, point, request):
    first = conn.execute(
        """
        SELECT r.code,r.asked,r.priority FROM caption_requests r JOIN caption_groups g ON g.code=r.group_code
        WHERE r.session=? AND r.state='waiting' AND r.mode=? AND r.language=? AND g.consent=1
        ORDER BY r.priority DESC,r.asked,r.code LIMIT 1
        """,(point["code"],request["mode"],request["language"]),
    ).fetchone()
    return dict(first) if first else None


def status(conn, data):
    current = item(conn,code(data,"request"))
    allocations = [dict(row) for row in conn.execute(
        """
        SELECT code,device,state,lease_starts,lease_ends FROM loan_reservations
        WHERE request=? ORDER BY code
        """, (current["code"],),
    )]
    participant = group(conn,current["group_code"])
    zone = session(conn,current["session"])
    useful = sum(unit["state"] in {"reserved","collected","returned"} for unit in allocations)
    active = sum(unit["state"] in {"reserved","collected"} for unit in allocations)
    return {
        "request":current, "pickup_zone":zone["zone"], "pickup_route":zone["accessible_route"],
        "group_consented":bool(participant["consent"]), "recorded_allocations":allocations,
        "unallocated":max(0,current["needed"]-useful), "outstanding":active,
    }
