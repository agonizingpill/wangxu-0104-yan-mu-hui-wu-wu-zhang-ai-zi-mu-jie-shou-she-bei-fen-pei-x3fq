from domain import group_book
from domain.seed import SESSION, request_payload
from tests.support import DeskCase


class GroupBookTest(DeskCase):
    def test_group_size_limits_devices(self):
        self.reject("declared participants",group_book.record,request_payload(needed=4))

    def test_unsigned_language_is_rejected(self):
        body={**request_payload(),"language":"ja"}
        self.reject("opted-in language",group_book.record,body)

    def test_withdrawn_consent_removes_queued_group(self):
        self.request()
        group_book.change_consent(self.conn,{"group":"TEAM-A","consent":False})
        self.assertEqual(group_book.item(self.conn,"REQ-MAIN")["state"],"withdrawn")
        self.assertFalse(group_book.queue(self.conn,{"session":SESSION})["queue"])

    def test_priority_then_earliest_reservation_orders_waitlist(self):
        self.request(asked=3200)
        self.request("REQ-LATE","TEAM-B",3220,2,3)
        self.assertEqual([x["code"] for x in group_book.queue(self.conn,{"session":SESSION})["queue"]],
                         ["REQ-LATE","REQ-MAIN"])

    def test_late_request_refused(self):
        self.reject("after the session",group_book.record,request_payload(asked=3610))

    def test_group_status_shows_device_progress(self):
        self.request()
        self.offer()
        self.reserve()
        status=group_book.status(self.conn,{"request":"REQ-MAIN"})
        self.assertEqual(status["outstanding"],2)
        self.assertEqual(status["unallocated"],0)
