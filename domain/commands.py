"""Caption desk commands exposed identically over CLI and HTTP."""
from domain import device_ranking, equipment_desk, event_map, group_book, loan_desk, loan_receipts
from domain.input import code

ANY = ("admin", "operator", "viewer")
STAFF = ("admin", "operator")
ADMIN = ("admin",)


def read_device(conn,body,_role):
    return equipment_desk.device(conn,code(body,"device"))


def read_group(conn,body,_role):
    return group_book.group(conn,code(body,"group"))


def bind(fn,roles):
    def handler(conn,body,_role):
        return fn(conn,body)
    return handler,roles


OPERATIONS = {
    "create-event":bind(event_map.add_event,ADMIN), "create-zone":bind(event_map.add_zone,ADMIN),
    "create-session":bind(event_map.add_session,ADMIN),"publish-event":bind(event_map.publish,ADMIN),
    "move-session":bind(event_map.move_session,ADMIN),"set-zone-state":bind(event_map.set_zone_state,ADMIN),
    "close-event":bind(event_map.close_event,ADMIN),"event-map":bind(event_map.roster,ANY),
    "register-device":bind(equipment_desk.register,ADMIN),"device-care":bind(equipment_desk.care,STAFF),
    "relocate-device":bind(equipment_desk.relocate,STAFF),"observe-reliability":bind(equipment_desk.observed,STAFF),
    "device-list":bind(equipment_desk.list_for,ANY),"condition-report":bind(equipment_desk.condition_report,ANY),
    "read-device":(read_device,ANY),"enroll-group":bind(group_book.enroll,STAFF),
    "change-consent":bind(group_book.change_consent,STAFF),"group-card":(read_group,STAFF),
    "request-receiver":bind(group_book.record,STAFF),"waiting-list":bind(group_book.queue,ANY),
    "withdraw-request":bind(group_book.withdraw,STAFF),"request-status":bind(group_book.status,ANY),
    "create-offer":bind(device_ranking.propose,STAFF),"compare-offer":bind(device_ranking.compare_offer,STAFF),
    "offer-history":bind(device_ranking.history,STAFF),"readiness-grid":bind(device_ranking.readiness,STAFF),"sign-reservation":bind(loan_desk.reserve,ADMIN),
    "record-visit":bind(loan_desk.visit,STAFF),"cancel-reservation":bind(loan_desk.cancel,ADMIN),
    "desk-loans":bind(loan_desk.active_desk,STAFF),
    "record-receipt":bind(loan_receipts.file_receipt,STAFF),
    "withdraw-receipt":bind(loan_receipts.withdraw_receipt,ADMIN),
    "receipt-ledger":bind(loan_receipts.ledger,ANY),
}
NO_REPLAY = frozenset({"event-map","device-list","condition-report","read-device","group-card",
                       "waiting-list","request-status","compare-offer","offer-history","desk-loans","readiness-grid",
                       "receipt-ledger"})
