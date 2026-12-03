from domain import equipment_desk, event_map, group_book
from domain.seed import MEETING, NORTH, SESSION, SOUTH
from tests.support import DeskCase


class InventoryTest(DeskCase):
    def test_wrong_mode_or_language_cannot_match(self):
        self.request()
        stock=equipment_desk.device(self.conn,"RX-N4")
        result=equipment_desk.fit(self.conn,stock,event_map.session(self.conn,SESSION),
                                  group_book.item(self.conn,"REQ-MAIN"))
        self.assertEqual(result,"channel_incompatible")

    def test_low_charge_cannot_be_ready(self):
        self.reject("35 percent",equipment_desk.care,{"device":"RX-N1","version":1,"state":"ready","charge":10})

    def test_blocked_pickup_desk_propagates(self):
        event_map.set_zone_state(self.conn,{"event":MEETING,"zone":SOUTH,"state":"blocked"})
        state=equipment_desk.condition_report(self.conn,{"event":MEETING})
        self.assertEqual(state["exceptions"]["RX-S1"],"route_blocked")

    def test_care_revision_is_checked(self):
        equipment_desk.care(self.conn,{"device":"RX-N1","version":1,"state":"ready","charge":81})
        self.reject("version changed",equipment_desk.care,{"device":"RX-N1","version":1,"state":"ready","charge":85})

    def test_relocation_with_outstanding_loan_is_blocked(self):
        self.request()
        picked=self.offer()["options"][0]["device"]
        self.reserve()
        self.reject("outstanding reservation",equipment_desk.relocate,{"device":picked,"zone":SOUTH})

    def test_local_operating_evidence_is_counted(self):
        before=equipment_desk.evidence(self.conn,MEETING)[("LINEN","display")]
        equipment_desk.observed(self.conn,{"event":MEETING,"line":"LINEN","mode":"display",
                                          "usable":False,"observation_ref":"OBS-NOW"})
        self.assertEqual(equipment_desk.evidence(self.conn,MEETING)[("LINEN","display")],
                         (before[0],before[1]+1))

    def test_collected_receiver_stays_unavailable_after_scheduled_end(self):
        self.request()
        selected=self.offer()["options"][0]["device"]
        units=self.reserve()["reserved"]
        unit=next(row for row in units if row["device"] == selected)
        self.visit(unit,at=3550)
        conflict=equipment_desk.upcoming(self.conn,selected,7200,8100)
        self.assertEqual(conflict["state"],"collected")
        self.visit(unit,step="return",at=5200,reference="LATE-RETURN")
        self.assertIsNone(equipment_desk.upcoming(self.conn,selected,7200,8100))
