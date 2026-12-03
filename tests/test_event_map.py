from domain import event_map
from domain.seed import MEETING, NORTH, SESSION, SOUTH
from tests.support import DeskCase


class EventMapTest(DeskCase):
    def test_map_binds_accessible_route(self):
        room=event_map.roster(self.conn,{"event":MEETING})
        self.assertEqual(room["sessions"][0]["zone"],NORTH)
        self.assertIn("坡道",room["sessions"][0]["accessible_route"])

    def test_stale_version_cannot_move_session(self):
        self.reject("revision is stale",event_map.move_session,{"session":SESSION,"zone":SOUTH,"version":8})

    def test_blocked_zone_increments_revision(self):
        start=event_map.session(self.conn,SESSION)
        event_map.set_zone_state(self.conn,{"event":MEETING,"zone":NORTH,"state":"blocked"})
        changed=event_map.session(self.conn,SESSION)
        self.assertEqual(changed["version"],start["version"]+1)
        with self.assertRaisesRegex(Exception,"route"):
            event_map.operational(changed)

    def test_published_session_cannot_gain_zone(self):
        self.reject("before publishing",event_map.add_zone,{"event":MEETING,"code":"NEW-Z","label":"temp","accessible_route":"ramp"})

    def test_active_reservation_prevents_move(self):
        self.request()
        self.offer()
        self.reserve()
        self.reject("Move existing",event_map.move_session,{"session":SESSION,"zone":SOUTH,"version":1})

    def test_close_withdraws_outstanding_wait(self):
        self.request()
        outcome=event_map.close_event(self.conn,{"event":MEETING})
        self.assertEqual(outcome["withdrawn_waiting_requests"],1)
        self.assertEqual(event_map.event(self.conn,MEETING)["state"],"closed")

    def test_empty_meeting_cannot_publish(self):
        event_map.add_event(self.conn,{"code":"EMPTY","name":"临时会","starts":50,"ends":100})
        self.reject("at least one",event_map.publish,{"event":"EMPTY"})
