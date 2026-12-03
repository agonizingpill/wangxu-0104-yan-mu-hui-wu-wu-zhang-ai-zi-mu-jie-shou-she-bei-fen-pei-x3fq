"""Sign a complete group reservation, confirm real pickup and return equipment."""
import json

from runtime.dispatch import canonical
from runtime.errors import BusinessError

from domain import device_ranking, equipment_desk, event_map, group_book
from domain.input import choice, code, integer, require_row, rows, transition


def reservation(conn, key):
    return require_row(conn.execute(
        "SELECT * FROM loan_reservations WHERE code=?", (key,),
    ).fetchone(),"Receiver reservation not found")


def verify_collection_choice(conn, request, offer, device_codes):
    if any(not isinstance(device, str) for device in device_codes):
        raise BusinessError("Receiver list must contain serial strings",400)
    selected = set(device_codes)
    if len(selected) != len(device_codes) or len(selected) != request["needed"]:
        raise BusinessError("Reservation must carry the exact group count of independent receivers")
    eligible = device_ranking.live_offer(conn,request,offer,json.loads(offer["result"]))
    if not selected <= eligible:
        raise BusinessError("Choose only currently offered receivers for this request")
    return selected


def evidence_stamp(conn, session):
    return canonical({
        "history":[(line,mode,win,total) for (line,mode),(win,total) in sorted(
            equipment_desk.evidence(conn,session["event"]).items())],
        "receipts":[(row["receipt"],row["version"],row["usable"],row["reservation"])
                    for row in equipment_desk.receipt_provenance(conn,session["event"])],
    })


def reserve(conn, data):
    request = group_book.item(conn,code(data,"request"))
    _, session = group_book.ensure_waiting(conn,request)
    offer = device_ranking.get(conn,code(data,"offer"))
    signature = code(data,"signature")
    device_codes = rows(data,"devices",40)
    selected = verify_collection_choice(conn,request,offer,device_codes)
    evidence = evidence_stamp(conn,session)
    bookings = []
    for index,serial in enumerate(sorted(selected),1):
        key = f"{signature}-{index:02}"
        conn.execute(
            """
            INSERT INTO loan_reservations(code,request,device,offer,lease_starts,lease_ends,signature,evidence_snapshot)
            VALUES(?,?,?,?,?,?,?,?)
            """, (key,request["code"],serial,offer["offer"],session["starts"],session["ends"],key,evidence),
        )
        bookings.append(reservation(conn,key))
    conn.execute("UPDATE caption_requests SET state='reserved' WHERE code=?",(request["code"],))
    transition(conn,request["code"],"signature-issued",signature)
    return {"request":request["code"],"reserved":bookings,"session_version":session["version"]}


def synchronize(conn, key):
    states = {row["state"] for row in conn.execute(
        "SELECT state FROM loan_reservations WHERE request=? AND state<>'cancelled'",(key,),
    )}
    state = "collected" if "collected" in states else "reserved" if "reserved" in states else "returned"
    conn.execute("UPDATE caption_requests SET state=? WHERE code=?", (state,key))
    return state


def verify_visit(conn, loan, data, kind):
    moment = integer(data,"at")
    event_map_session = event_map.session(conn,group_book.item(conn,loan["request"])["session"])
    receiver = equipment_desk.device(conn,loan["device"])
    if code(data,"confirmed_device") != receiver["code"] or code(data,"locker") != receiver["zone"]:
        raise BusinessError("Physical receiver serial and pickup desk must both match")
    if kind == "collect":
        event_map.operational(event_map_session)
        group = group_book.group(conn,group_book.item(conn,loan["request"])["group_code"])
        if not group["consent"]:
            raise BusinessError("Consent was withdrawn before pickup; cancel the reservation")
        desk = event_map.zone(conn,event_map_session["event"],receiver["zone"])
        if desk["state"] != "ready":
            raise BusinessError("Receiver pickup desk route is blocked")
        earliest = max(0,loan["lease_starts"]-300)
        if not earliest <= moment <= loan["lease_starts"]:
            raise BusinessError("Receiver must be collected during the five-minute pickup window")
    else:
        previous = conn.execute(
            "SELECT at FROM loan_visits WHERE reservation=? AND kind='collect'",(loan["code"],),
        ).fetchone()
        if not previous or moment < previous["at"]:
            raise BusinessError("Return clock cannot precede collection")
    return moment


def visit(conn,data):
    key = code(data,"reservation")
    loan = reservation(conn,key)
    kind = choice(data,"kind",{"collect","return"})
    expected = "reserved" if kind=="collect" else "collected"
    if loan["state"] != expected:
        raise BusinessError(f"Receiver must be {expected} before this visit")
    moment = verify_visit(conn,loan,data,kind)
    conn.execute(
        "INSERT INTO loan_visits(reference,reservation,kind,at,locker,confirmed_device) VALUES(?,?,?,?,?,?)",
        (code(data,"reference"),key,kind,moment,code(data,"locker"),code(data,"confirmed_device")),
    )
    target = "collected" if kind=="collect" else "returned"
    conn.execute("UPDATE loan_reservations SET state=? WHERE code=?",(target,key))
    group_state=synchronize(conn,loan["request"])
    transition(conn,key,target,loan["device"])
    return {"reservation":reservation(conn,key),"request_state":group_state, "late":kind=="return" and moment>loan["lease_ends"]}


def cancel(conn,data):
    current=group_book.item(conn,code(data,"request"))
    if current["state"]!="reserved":
        raise BusinessError("Only an entirely uncollected reservation can be cancelled")
    outstanding=[dict(row) for row in conn.execute(
        "SELECT * FROM loan_reservations WHERE request=? AND state='reserved' ORDER BY code",(current["code"],),
    )]
    if len(outstanding)!=current["needed"]:
        raise BusinessError("A partial exception requires the physical desk to reconcile all units")
    clock=integer(data,"at")
    reason=choice(data,"reason",{"no_show","consent_withdrawn","moved"})
    if reason=="no_show" and clock<=outstanding[0]["lease_starts"]:
        raise BusinessError("No-show expiry needs the collection deadline to have passed")
    if reason=="consent_withdrawn" and group_book.group(conn,current["group_code"])["consent"]:
        raise BusinessError("Use the recorded consent withdrawal before cancelling for this reason")
    docket=code(data,"reference")
    for index,unit in enumerate(outstanding,1):
        desk=equipment_desk.device(conn,unit["device"])
        conn.execute(
            "INSERT INTO loan_visits(reference,reservation,kind,at,locker,confirmed_device) VALUES(?,?,'cancel',?,?,?)",
            (f"{docket}-{index:02}",unit["code"],clock,desk["zone"],unit["device"]),
        )
    conn.execute("UPDATE loan_reservations SET state='cancelled' WHERE request=? AND state='reserved'",(current["code"],))
    conn.execute("UPDATE caption_requests SET state='withdrawn' WHERE code=?",(current["code"],))
    transition(conn,current["code"],"reservation-cancelled",reason)
    return {"cancelled":len(outstanding),"request":current["code"],"reason":reason}


def active_desk(conn,data):
    assembly=event_map.event(conn,code(data,"event"))
    room=code(data,"zone")
    event_map.zone(conn,assembly["code"],room)
    column=conn.execute(
        """
        SELECT l.code,l.device,l.state,l.lease_starts,l.lease_ends,s.code AS session
        FROM loan_reservations l JOIN caption_devices d ON d.code=l.device
        JOIN caption_requests r ON r.code=l.request JOIN caption_sessions s ON s.code=r.session
        WHERE d.event=? AND d.zone=? AND l.state IN ('reserved','collected') ORDER BY l.lease_starts,l.code
        """,(assembly["code"],room),
    ).fetchall()
    return {"event":assembly["code"],"zone":room,"loans":[dict(row) for row in column]}
