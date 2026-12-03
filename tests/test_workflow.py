from domain import device_ranking, group_book, loan_desk
from domain.seed import demo, seed
from runtime.dispatch import invoke
from runtime.storage import connect

from tests.support import DeskCase


class WorkflowTest(DeskCase):
    def test_demo_propagates_signatures_into_waiting_pool(self):
        outcome=demo(self.conn)
        self.assertEqual((outcome["initial_queue_later"],outcome["promoted"]),("waiting_turn","ready"))
        self.assertEqual(outcome["handoff"]["request"]["state"],"returned")

    def test_seeding_preserves_collected_assets(self):
        self.request()
        self.offer()
        units=self.reserve()["reserved"]
        self.visit(units[0])
        seed(self.conn)
        self.assertEqual(loan_desk.reservation(self.conn,units[0]["code"])["state"],"collected")

    def test_cli_dispatch_changes_survive_fresh_connection(self):
        body={"group":"TEAM-B","consent":False}
        self.assertFalse(invoke("change-consent",body,"operator",self.path)["consent"])
        with connect(self.path) as extra:
            self.assertFalse(group_book.group(extra,"TEAM-B")["consent"])

    def test_cancelled_loans_unblock_next_eligible_group(self):
        self.request()
        self.request("REQ-NEXT","TEAM-B",3220)
        self.offer()
        self.reserve()
        self.assertEqual(self.offer("REQ-NEXT","OFF-LATER")["status"],"ready")
        loan_desk.cancel(self.conn,{"request":"REQ-MAIN","reason":"no_show","at":3605,"reference":"VOID"})
        summary=self.offer("REQ-NEXT","OFF-AFTER")
        self.assertEqual(summary["status"],"ready")
        self.assertEqual(len(summary["options"]),3)

    def test_http_role_contract_rejects_viewer_mutation(self):
        with self.assertRaisesRegex(Exception,"Role"):
            invoke("enroll-group",{},"viewer",self.path)
