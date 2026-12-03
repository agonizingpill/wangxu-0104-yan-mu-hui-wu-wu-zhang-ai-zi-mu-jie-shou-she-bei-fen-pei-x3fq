"""Produce current fair device offers from desk suitability and learned reliability."""
from hashlib import sha256
import json
from math import log1p, sqrt

from runtime.dispatch import canonical
from runtime.errors import BusinessError

from domain import equipment_desk, group_book
from domain.input import code, integer, require_row

PROTOCOL = "caption-routing-v1"


def posterior(success, total):
    if not 0 <= success <= total:
        raise ValueError("Receiver observations have inconsistent counts")
    return (success + 2.0) / (total + 4.0)


def rank_device(item, point, history):
    wins, seen = history.get((item["model"], item["mode"]), (0, 0))
    estimated = posterior(wins, seen)
    same_zone = item["zone"] == point["zone"]
    local = 0.55 if same_zone else 0.0
    charge = item["charge"] / 500
    exploration = 0.12 * sqrt(log1p(sum(total for _,total in history.values())) / (seen+4))
    return {
        "device": item["code"], "zone": item["zone"], "model": item["model"],
        "score": round(local+charge+estimated+exploration,7), "reliability": round(estimated,6),
        "same_zone": same_zone, "evidence_count": seen,
        "exploration": round(exploration,6),
    }


def with_diversity(candidates, limit):
    pool = sorted(candidates, key=lambda item: (-item["score"],item["device"]))
    selected = []
    seen_models = set()
    while pool and len(selected) < limit:
        best = max(pool,key=lambda item: (
            round(item["score"] + (0.07 if item["model"] not in seen_models else 0.0),7),
        ))
        seen_models.add(best["model"])
        selected.append(best)
        pool.remove(best)
    return selected


def snapshot(conn, current):
    group, point = group_book.ensure_waiting(conn,current)
    top = group_book.oldest_compatible(conn,point,current)
    inventory = equipment_desk.list_for(conn,{"event":point["event"]})["devices"]
    history = equipment_desk.evidence(conn,point["event"])
    receipts = equipment_desk.receipt_provenance(conn,point["event"])
    current_items, rejected, versions = [], {}, []
    for item in inventory:
        blocker = equipment_desk.fit(conn,item,point,current)
        versions.append((item["code"],item["version"],blocker))
        if blocker:
            rejected[item["code"]] = blocker
        else:
            current_items.append(rank_device(item,point,history))
    stamp = sha256(canonical({
        "version":PROTOCOL,"session":point["version"],"group":group["version"],
        "top":top,"stock":versions,
        "history":[(line,mode,win,total) for (line,mode),(win,total) in sorted(history.items())],
        "receipts":[(row["receipt"],row["version"],row["usable"],row["reservation"]) for row in receipts],
    }).encode()).hexdigest()
    return stamp,point,top,current_items,rejected


def get(conn, key):
    return require_row(conn.execute(
        "SELECT * FROM ranking_offers WHERE offer=?", (key,),
    ).fetchone(),"Receiver recommendation not found")


def propose(conn, data):
    identifier = code(data,"offer")
    request = group_book.item(conn,code(data,"request"))
    limit = integer(data,"limit",minimum=1,maximum=40)
    if limit < request["needed"]:
        raise BusinessError("Offer length must cover the requested group size")
    stamp,point,top,candidates,rejected = snapshot(conn,request)
    options = with_diversity(candidates,limit)
    if top["code"] != request["code"]:
        status = "waiting_turn"
    elif len(options) < request["needed"]:
        status = "waiting_equipment"
    else:
        status = "ready"
    result = {
        "offer":identifier,"request":request["code"],"session_version":point["version"],
        "snapshot":stamp,"status":status,"queue_head":top["code"],"options":options,"blocked":rejected,
        "votes":equipment_desk.vote_summary(conn,point["event"]),
    }
    conn.execute("INSERT INTO ranking_offers VALUES(?,?,?,?)",(identifier,request["code"],stamp,canonical(result)))
    return result


def live_offer(conn, request, offer_row, submitted):
    place, _, lead, current, _ = snapshot(conn,request)
    if offer_row["request"] != request["code"] or offer_row["snapshot"] != place:
        raise BusinessError("Refresh the receiver offer after queue, map, or stock changes")
    if submitted["status"] != "ready" or lead["code"] != request["code"]:
        raise BusinessError("This request is still waiting for its fair collection turn")
    options = {candidate["device"] for candidate in current}
    ranked = {candidate["device"] for candidate in submitted["options"]}
    return options & ranked


def history(conn, data):
    request = group_book.item(conn,code(data,"request"))
    return {"offers":[{"offer": row["offer"],"snapshot":row["snapshot"]} for row in conn.execute(
        "SELECT offer,snapshot FROM ranking_offers WHERE request=? ORDER BY offer LIMIT 30",(request["code"],),
    )]}


def compare_offer(conn, data):
    """Explain stale issued recommendations without altering the waiting order."""
    key = code(data,"offer")
    record = get(conn,key)
    current_request = group_book.item(conn,record["request"])
    if current_request["state"] != "waiting":
        return {"offer":key,"fresh":False,"reason":"request_no_longer_waiting","removed":[],"new":[]}
    stamp,point,first,current,blockers = snapshot(conn,current_request)
    stored = json.loads(record["result"])
    before = {item["device"] for item in stored["options"]}
    latest = {item["device"] for item in current}
    return {
        "offer":key,"fresh":stamp==record["snapshot"],"queue_head":first["code"],
        "session_version":point["version"],"previous_version":stored["session_version"],
        "removed":[{"device":serial,"reason":blockers[serial]} for serial in sorted(before-latest) if serial in blockers],
        "new":sorted(latest-before),
    }


def readiness(conn, data):
    request = group_book.item(conn, code(data, "request"))
    _, point, lead, devices, blocked = snapshot(conn, request)
    counts = {}
    for device in devices:
        zone_code = device["zone"]
        counts[zone_code] = counts.get(zone_code, 0) + 1
    return {
        "request": request["code"], "needed": request["needed"],
        "desk": point["zone"], "availability_by_zone": counts, "unavailable": len(blocked),
        "queue_head": lead["code"], "can_prepare_partial": 0 < len(devices) < request["needed"],
    }
