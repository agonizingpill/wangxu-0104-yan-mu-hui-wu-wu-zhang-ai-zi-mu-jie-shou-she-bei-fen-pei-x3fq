from domain import equipment_desk, group_book, loan_desk
from domain.seed import MEETING, NORTH
from tests.support import DeskCase


class LoanDeskTest(DeskCase):
    def setUp(self):
        super().setUp()
        self.request()
        self.offer()

    def test_duplicate_devices_block_allocation(self):
        self.reject("exact group count",loan_desk.reserve,
                    {"request":"REQ-MAIN","offer":"OFF-MAIN","signature":"DOUBLE","devices":["RX-N1","RX-N1"]})

    def test_care_change_invalidates_signed_offer(self):
        equipment_desk.care(self.conn,{"device":"RX-N1","version":1,"state":"ready","charge":78})
        self.reject("Refresh",loan_desk.reserve,
                    {"request":"REQ-MAIN","offer":"OFF-MAIN","signature":"OLD","devices":["RX-N1","RX-N2"]})

    def test_physical_serial_matches_before_pickup(self):
        unit=self.reserve()["reserved"][0]
        with self.assertRaisesRegex(Exception,"serial"):
            self.visit(unit,confirmed_device="WRONG")

    def test_permission_withdrawn_blocks_collection(self):
        unit=self.reserve()["reserved"][0]
        group_book.change_consent(self.conn,{"group":"TEAM-A","consent":False})
        with self.assertRaisesRegex(Exception,"Consent was withdrawn"):
            self.visit(unit)

    def test_returns_release_devices_and_group_status(self):
        units=self.reserve()["reserved"]
        for index,unit in enumerate(units):
            self.visit(unit,reference=f"IN-{index}",at=3530)
            result=self.visit(unit,step="return",reference=f"OUT-{index}",at=4820)
        self.assertEqual(result["request_state"],"returned")
        self.assertTrue(result["late"])
        self.assertEqual(loan_desk.active_desk(self.conn,{"event":MEETING,"zone":NORTH})["loans"],[])

    def test_early_no_show_does_not_release_stock(self):
        self.reserve()
        self.reject("deadline",loan_desk.cancel,{"request":"REQ-MAIN","at":3550,"reason":"no_show","reference":"EXP"})
