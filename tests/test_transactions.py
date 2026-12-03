from concurrent.futures import ThreadPoolExecutor

from domain import event_map, group_book
from domain.seed import MEETING, NORTH, SESSION, request_payload
from runtime.dispatch import invoke
from runtime.errors import BusinessError
from runtime.storage import connect

from tests.support import DeskCase


class ConcurrentDeskTest(DeskCase):
    def test_concurrent_signature_only_commits_once(self):
        request = request_payload()
        invoke("request-receiver", request, "operator", self.path)
        offer = invoke("create-offer", {"request": request["code"], "offer": "RACE-OFF", "limit": 3}, "operator", self.path)
        receivers = [row["device"] for row in offer["options"][:2]]

        def sign(label):
            try:
                response = invoke(
                    "sign-reservation",
                    {"request": request["code"], "offer": "RACE-OFF", "devices": receivers, "signature": label},
                    "admin", self.path,
                )
            except BusinessError as error:
                return ("blocked", str(error))
            return ("signed", len(response["reserved"]))

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(sign, ["FIRST-SIGN", "SECOND-SIGN"]))
        self.assertEqual(sorted(status for status,_ in results), ["blocked", "signed"])
        with connect(self.path) as database:
            result = group_book.status(database, {"request": "REQ-MAIN"})
            self.assertEqual(result["outstanding"], 2)

    def test_desk_shift_version_survives_call_and_restart(self):
        before = invoke("event-map", {"event": MEETING}, "viewer", self.path)
        invoke("set-zone-state", {"event": MEETING, "zone": NORTH, "state": "blocked"}, "admin", self.path)
        after = invoke("event-map", {"event": MEETING}, "viewer", self.path)
        self.assertGreater(after["sessions"][0]["version"], before["sessions"][0]["version"])
        with connect(self.path) as database:
            self.assertEqual(event_map.session(database, SESSION)["zone_state"], "blocked")

    def test_idempotency_changes_cannot_reserve_twice(self):
        request = request_payload()
        accepted = invoke("request-receiver", request, "operator", self.path, "desk-submission")
        repeated = invoke("request-receiver", request, "operator", self.path, "desk-submission")
        self.assertEqual(accepted, repeated)
        with self.assertRaisesRegex(BusinessError, "different body"):
            invoke("request-receiver", {**request, "needed": 1}, "operator", self.path, "desk-submission")

    def test_waiting_list_observes_explicitly_logged_withdrawal(self):
        request = request_payload()
        invoke("request-receiver", request, "operator", self.path)
        result = invoke("withdraw-request", {"request": request["code"]}, "operator", self.path)
        self.assertEqual(result["state"], "withdrawn")
        waitlist = invoke("waiting-list", {"session": SESSION}, "viewer", self.path)
        self.assertEqual(waitlist["queue"], [])
