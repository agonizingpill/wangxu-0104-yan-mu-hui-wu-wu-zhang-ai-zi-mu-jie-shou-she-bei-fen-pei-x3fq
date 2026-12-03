"""Track caption receivers, receiver care, availability and operating evidence."""
from runtime.errors import BusinessError

from domain.event_map import event, zone
from domain.input import boolean, choice, code, integer, require_row, rows, transition, value

MODES = {"display", "loop"}
STATES = {"ready", "charging", "maintenance", "retired"}
COOLDOWN = 90


def device(conn, serial):
    item = require_row(
        conn.execute("SELECT * FROM caption_devices WHERE code=?", (serial,)).fetchone(),
        "Caption receiver not found",
    )
    item["languages"] = [row["language"] for row in conn.execute(
        "SELECT language FROM device_languages WHERE device=? ORDER BY language", (serial,),
    )]
    return item


def register(conn, data):
    serial = code(data, "code")
    event_key = code(data, "event")
    zone_key = code(data, "zone")
    assembly = event(conn, event_key)
    zone(conn, event_key, zone_key)
    if assembly["state"] == "closed":
        raise BusinessError("A closed meeting cannot receive additional equipment")
    languages = rows(data, "languages", 8)
    if any(not isinstance(language, str) or not 2 <= len(language) <= 12 for language in languages):
        raise BusinessError("Use two- to twelve-character language tags", 400)
    if len(set(languages)) != len(languages):
        raise BusinessError("Receiver language tags may not repeat")
    mode = choice(data, "mode", MODES)
    charge = integer(data, "charge", maximum=100)
    model = value(data, "model", minimum=2)
    conn.execute(
        "INSERT INTO caption_devices(code,model,mode,zone,event,charge) VALUES(?,?,?,?,?,?)",
        (serial, model, mode, zone_key, event_key, charge),
    )
    conn.executemany(
        "INSERT INTO device_languages(device,language) VALUES(?,?)",
        [(serial, language) for language in languages],
    )
    transition(conn, serial, "device-registered", zone_key)
    return device(conn, serial)


def upcoming(conn, serial, start, finish):
    row = conn.execute(
        """
        SELECT code,request,state,lease_starts,lease_ends FROM loan_reservations
        WHERE device=? AND state IN ('reserved','collected')
        AND (state='collected' OR (lease_starts<? AND lease_ends+?>?)) ORDER BY lease_starts LIMIT 1
        """, (serial, finish + COOLDOWN, COOLDOWN, start),
    ).fetchone()
    return dict(row) if row else None


def care(conn, data):
    unit = device(conn, code(data, "device"))
    state = choice(data, "state", STATES)
    charge = integer(data, "charge", maximum=100)
    if unit["state"] == "retired":
        raise BusinessError("Retired receiver cannot be placed back into circulation")
    expected = integer(data, "version", minimum=1)
    if expected != unit["version"]:
        raise BusinessError("Receiver condition version changed")
    issued = conn.execute(
        """
        SELECT 1 FROM loan_reservations WHERE device=? AND state IN ('reserved','collected') LIMIT 1
        """, (unit["code"],),
    ).fetchone()
    if issued and (state != "ready" or charge < 35):
        raise BusinessError("Resolve the active receiver loan before changing its condition")
    if state == "ready" and charge < 35:
        raise BusinessError("Receiver must have at least 35 percent charge for ready status")
    conn.execute(
        "UPDATE caption_devices SET state=?,charge=?,version=version+1 WHERE code=?",
        (state, charge, unit["code"]),
    )
    transition(conn, unit["code"], "device-care", f"{state}:{charge}")
    return device(conn, unit["code"])


def relocate(conn, data):
    unit = device(conn, code(data, "device"))
    destination = zone(conn, unit["event"], code(data, "zone"))
    if destination["state"] != "ready" or unit["state"] != "ready":
        raise BusinessError("Both receiver and relocation desk need ready status")
    outstanding = conn.execute(
        "SELECT 1 FROM loan_reservations WHERE device=? AND state IN ('reserved','collected')",
        (unit["code"],),
    ).fetchone()
    if outstanding:
        raise BusinessError("Receiver cannot move with an outstanding reservation")
    conn.execute("UPDATE caption_devices SET zone=?,version=version+1 WHERE code=?", (destination["code"], unit["code"]))
    transition(conn, unit["code"], "device-relocated", destination["code"])
    return device(conn, unit["code"])


def fit(conn, item, session, request):
    if item["state"] != "ready":
        return "device_not_ready"
    if item["version"] < 1 or item["charge"] < 35:
        return "insufficient_charge"
    if item["mode"] != request["mode"] or request["language"] not in item["languages"]:
        return "channel_incompatible"
    desk = zone(conn, session["event"], item["zone"])
    if desk["state"] != "ready":
        return "pickup_desk_blocked"
    if upcoming(conn, item["code"], session["starts"], session["ends"]):
        return "occupied_in_session"
    return None


def observed(conn, data):
    assembly = event(conn, code(data, "event"))
    ref = code(data, "observation_ref")
    line = code(data, "line")
    mode = choice(data, "mode", MODES)
    used = boolean(data, "usable")
    conn.execute(
        "INSERT INTO device_observations(event,line,mode,used,observed_ref) VALUES(?,?,?,?,?)",
        (assembly["code"], line, mode, used, ref),
    )
    return {"line": line, "mode": mode, "usable": used, "reference": ref}


def evidence(conn, event_key):
    return {
        (row["line"], row["mode"]): (row["success"], row["total"])
        for row in conn.execute(
            """
            SELECT line,mode,SUM(used) AS success,COUNT(*) AS total FROM device_observations
            WHERE event=? GROUP BY line,mode
            """, (event_key,),
        )
    }


def list_for(conn, data):
    event_key = code(data, "event")
    event(conn, event_key)
    return {"devices": [device(conn,row["code"]) for row in conn.execute(
        "SELECT code FROM caption_devices WHERE event=? ORDER BY zone,code LIMIT 100", (event_key,),
    )]}


def condition_report(conn, data):
    assembly = event(conn, code(data, "event"))
    failures = {}
    ready_by_desk = {}
    receivers = list_for(conn,{"event":assembly["code"]})["devices"]
    for item in receivers:
        if item["state"] != "ready":
            failures[item["code"]] = item["state"]
        elif item["charge"] < 35:
            failures[item["code"]] = "low_battery"
        else:
            pickup = zone(conn,assembly["code"],item["zone"])
            if pickup["state"] != "ready":
                failures[item["code"]] = "route_blocked"
            else:
                ready_by_desk[item["zone"]] = ready_by_desk.get(item["zone"],0)+1
    return {"event":assembly["code"],"ready_by_zone":ready_by_desk,"exceptions":failures}
