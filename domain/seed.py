"""Install a portable receiver desk and replay actual reservation transitions."""
from runtime.errors import BusinessError

from domain import device_ranking, equipment_desk, event_map, group_book, loan_desk, loan_receipts

MEETING="CAP-FAIR"
SESSION="TAKE-3600"
NORTH="FLOOR-NORTH"
SOUTH="FLOOR-SOUTH"

GROUPS=(
    ("TEAM-A","松桥合办组","zh-CN","display",3),
    ("TEAM-B","松桥来访组","zh-CN","display",3),
    ("TEAM-LOOP","签到转述组","en","loop",1),
)
UNITS=(
    ("RX-N1","LINEN",NORTH,"display",85,"zh-CN"),
    ("RX-N2","SHORE",NORTH,"display",77,"zh-CN"),
    ("RX-N3","LINEN",NORTH,"display",70,"zh-CN"),
    ("RX-S1","FERRY",SOUTH,"display",100,"zh-CN"),
    ("RX-S2","LARK",SOUTH,"loop",91,"en"),
    ("RX-N4","LARK",NORTH,"loop",92,"en"),
)


def seed(conn):
    conn.execute(
        "INSERT OR IGNORE INTO caption_events(code,name,starts,ends,state) VALUES(?,?,?,?,'published')",
        (MEETING,"松桥年度交流会",3000,10800),
    )
    conn.executemany(
        "INSERT OR IGNORE INTO caption_zones(event,code,label,accessible_route) VALUES(?,?,?,?)",
        [(MEETING,NORTH,"北门字幕台","北门直入坡道"),(MEETING,SOUTH,"南门字幕台","中庭电梯抵达南门")],
    )
    conn.executemany(
        "INSERT OR IGNORE INTO caption_sessions(code,event,zone,starts,ends,channel) VALUES(?,?,?,?,?,?)",
        [(SESSION,MEETING,NORTH,3600,4800,"CH-01"),("PANEL-7200",MEETING,SOUTH,7200,8100,"CH-02")],
    )
    for group,label,language,mode,people in GROUPS:
        conn.execute("INSERT OR IGNORE INTO caption_groups(code,label,members,consent) VALUES(?,?,?,1)",
                     (group,label,people))
        conn.execute("INSERT OR IGNORE INTO group_needs VALUES(?,?,?)",(group,language,mode))
    for serial,model,zone,mode,charge,language in UNITS:
        conn.execute(
            "INSERT OR IGNORE INTO caption_devices(code,model,mode,zone,event,charge) VALUES(?,?,?,?,?,?)",
            (serial,model,mode,zone,MEETING,charge),
        )
        conn.execute("INSERT OR IGNORE INTO device_languages VALUES(?,?)",(serial,language))
    conn.executemany(
        "INSERT OR IGNORE INTO device_observations VALUES(?,?,?,?,?)",
        [(MEETING,model,mode,int(index<success),f"ARC-{model}-{index}")
         for model,mode,success in (("LINEN","display",10),("SHORE","display",9),("FERRY","display",8),("LARK","loop",10))
         for index in range(12)],
    )
    return {"event":MEETING,"groups":len(GROUPS),"receivers":len(UNITS),"observations":48}


def request_payload(identifier="REQ-MAIN",group="TEAM-A",asked=3210,needed=2,priority=1):
    return {"code":identifier,"session":SESSION,"group":group,"needed":needed,"asked":asked,
            "priority":priority,"language":"zh-CN","mode":"display"}


def device_visit(unit,kind,label,when):
    return {"reservation":unit["code"],"kind":kind,"reference":label,"at":when,
            "locker":NORTH,"confirmed_device":unit["device"]}


def demo(conn):
    main=group_book.record(conn,request_payload())
    waiting=group_book.record(conn,request_payload("REQ-LATER","TEAM-B",3220,3))
    blocked=device_ranking.propose(conn,{"request":waiting["code"],"offer":"OFFER-LATER","limit":3})
    initial=device_ranking.propose(conn,{"request":main["code"],"offer":"OFFER-MAIN","limit":3})
    selected=[row["device"] for row in initial["options"][:2]]
    reservation=loan_desk.reserve(conn,{"request":main["code"],"offer":initial["offer"],"signature":"PICK-MAIN","devices":selected})
    first=reservation["reserved"][0]
    rejected=""
    try:
        loan_desk.visit(conn,device_visit(first,"collect","TOO-EARLY",2500))
    except BusinessError as exc:
        rejected=str(exc)
    for index,unit in enumerate(reservation["reserved"]):
        loan_desk.visit(conn,device_visit(unit,"collect",f"HAND-{index}",3540))
        loan_desk.visit(conn,device_visit(unit,"return",f"BACK-{index}",4820))
    moved=device_ranking.propose(conn,{"request":waiting["code"],"offer":"OFFER-PROMOTED","limit":3})
    receipt=loan_receipts.file_receipt(conn,{"receipt":"RC-HAND-1","reservation":reservation["reserved"][0]["code"],
                                             "version":1,"usable":True})
    after_receipt=device_ranking.propose(conn,{"request":waiting["code"],"offer":"OFFER-SAMPLED","limit":3})
    return {
        "event":event_map.roster(conn,{"event":MEETING})["event"],"initial_queue_later":blocked["status"],
        "promoted":moved["status"],"early_pickup_guard":rejected,
        "initial_devices":selected,"handoff":group_book.status(conn,{"request":main["code"]}),
        "receipt_sampled":receipt["sampled"],
        "stale_after_receipt":[row["offer"] for row in receipt["stale_offers"]],
        "sampled_promoted":after_receipt["status"],
        "device_summary":equipment_desk.condition_report(conn,{"event":MEETING}),
    }
