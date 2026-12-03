"""Control meeting publication, session revisions and the accessible desk map."""
from runtime.errors import BusinessError

from domain.input import choice, code, integer, require_row, transition, value


def event(conn, key):
    return require_row(
        conn.execute("SELECT * FROM caption_events WHERE code=?", (key,)).fetchone(),
        "Caption meeting not found",
    )


def session(conn, key):
    return require_row(
        conn.execute(
            """
            SELECT s.*,z.label,z.accessible_route,z.state AS zone_state,e.state AS event_state
            FROM caption_sessions s JOIN caption_events e ON e.code=s.event
            JOIN caption_zones z ON z.event=s.event AND z.code=s.zone
            WHERE s.code=?
            """, (key,),
        ).fetchone(),
        "Caption session not found",
    )


def zone(conn, event_key, zone_key):
    return require_row(
        conn.execute(
            "SELECT * FROM caption_zones WHERE event=? AND code=?", (event_key, zone_key),
        ).fetchone(),
        "Caption pickup zone not found",
    )


def add_event(conn, data):
    event_code = code(data, "code")
    name = value(data, "name", minimum=2)
    opens = integer(data, "starts")
    closes = integer(data, "ends")
    if not 45 <= closes - opens <= 21600:
        raise BusinessError("Meeting must last between 45 seconds and six hours")
    conn.execute(
        "INSERT INTO caption_events(code,name,starts,ends) VALUES(?,?,?,?)",
        (event_code, name, opens, closes),
    )
    transition(conn, event_code, "meeting-drafted", name)
    return event(conn, event_code)


def add_zone(conn, data):
    event_code = code(data, "event")
    zone_code = code(data, "code")
    assembly = event(conn, event_code)
    if assembly["state"] != "draft":
        raise BusinessError("Add pickup zones before publishing the meeting")
    label = value(data, "label", minimum=2)
    route = value(data, "accessible_route", minimum=3, maximum=140)
    conn.execute(
        "INSERT INTO caption_zones(event,code,label,accessible_route) VALUES(?,?,?,?)",
        (event_code, zone_code, label, route),
    )
    return zone(conn, event_code, zone_code)


def add_session(conn, data):
    key = code(data, "code")
    event_key = code(data, "event")
    zone_key = code(data, "zone")
    assembly = event(conn, event_key)
    if assembly["state"] != "draft":
        raise BusinessError("Register sessions before publishing the meeting")
    zone(conn, event_key, zone_key)
    starts = integer(data, "starts")
    ends = integer(data, "ends")
    if not assembly["starts"] <= starts < ends <= assembly["ends"]:
        raise BusinessError("Session must fit the meeting schedule")
    channel = code(data, "channel")
    conn.execute(
        """
        INSERT INTO caption_sessions(code,event,zone,starts,ends,channel)
        VALUES(?,?,?,?,?,?)
        """, (key, event_key, zone_key, starts, ends, channel),
    )
    return session(conn, key)


def publish(conn, data):
    key = code(data, "event")
    entry = event(conn, key)
    if entry["state"] != "draft":
        raise BusinessError("Only a draft meeting can be published")
    if not conn.execute("SELECT 1 FROM caption_sessions WHERE event=?", (key,)).fetchone():
        raise BusinessError("Meeting needs at least one caption session")
    conn.execute("UPDATE caption_events SET state='published',version=version+1 WHERE code=?", (key,))
    transition(conn, key, "meeting-published", entry["name"])
    return event(conn, key)


def operational(session_row):
    if session_row["event_state"] != "published" or session_row["state"] == "cancelled":
        raise BusinessError("Caption session is unavailable for allocation")
    if session_row["zone_state"] != "ready":
        raise BusinessError("Accessible pickup route to this zone is blocked")


def move_session(conn, data):
    current = session(conn, code(data, "session"))
    operational(current)
    destination = zone(conn, current["event"], code(data, "zone"))
    if destination["state"] != "ready" or destination["code"] == current["zone"]:
        raise BusinessError("Session needs a different accessible destination")
    expected = integer(data, "version", minimum=1)
    if expected != current["version"]:
        raise BusinessError("Session map revision is stale")
    active = conn.execute(
        """
        SELECT 1 FROM loan_reservations l JOIN caption_requests r ON r.code=l.request
        WHERE r.session=? AND l.state IN ('reserved','collected') LIMIT 1
        """, (current["code"],),
    ).fetchone()
    if active:
        raise BusinessError("Move existing receivers or cancel them before moving the session")
    conn.execute(
        "UPDATE caption_sessions SET zone=?,state='moved',version=version+1 WHERE code=?",
        (destination["code"], current["code"]),
    )
    transition(conn, current["code"], "session-moved", destination["code"])
    return session(conn, current["code"])


def set_zone_state(conn, data):
    event_code = code(data, "event")
    zone_code = code(data, "zone")
    zone(conn, event_code, zone_code)
    state = choice(data, "state", {"ready", "blocked"})
    conn.execute("UPDATE caption_zones SET state=? WHERE event=? AND code=?", (state, event_code, zone_code))
    conn.execute("UPDATE caption_sessions SET version=version+1 WHERE event=? AND zone=?", (event_code, zone_code))
    transition(conn, f"{event_code}:{zone_code}", "zone-route", state)
    return zone(conn, event_code, zone_code)


def roster(conn, data):
    key = code(data, "event")
    assembly = event(conn, key)
    zones = [dict(row) for row in conn.execute("SELECT * FROM caption_zones WHERE event=? ORDER BY code", (key,))]
    items = [session(conn, row["code"]) for row in conn.execute(
        "SELECT code FROM caption_sessions WHERE event=? ORDER BY starts,code", (key,),
    )]
    return {"event": assembly, "zones": zones, "sessions": items}


def close_event(conn, data):
    key = code(data, "event")
    current = event(conn, key)
    if current["state"] != "published":
        raise BusinessError("Only a published meeting can be closed")
    open_loans = conn.execute(
        """
        SELECT COUNT(*) AS n FROM loan_reservations l JOIN caption_requests r ON r.code=l.request
        JOIN caption_sessions s ON s.code=r.session WHERE s.event=? AND l.state IN ('reserved','collected')
        """, (key,),
    ).fetchone()["n"]
    if open_loans:
        raise BusinessError("Collect returns or cancel uncollected units before closing the meeting")
    cancelled = conn.execute(
        """
        UPDATE caption_requests SET state='withdrawn' WHERE state='waiting'
        AND session IN (SELECT code FROM caption_sessions WHERE event=?)
        """, (key,),
    ).rowcount
    conn.execute("UPDATE caption_events SET state='closed',version=version+1 WHERE code=?", (key,))
    transition(conn,key,"meeting-closed",str(cancelled))
    return {"event":event(conn,key),"withdrawn_waiting_requests":cancelled}
