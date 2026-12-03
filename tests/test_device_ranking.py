from domain import device_ranking, equipment_desk, event_map
from domain.seed import MEETING, NORTH, SESSION
from tests.support import DeskCase


class RankTest(DeskCase):
    def test_local_suitable_receivers_rank_before_remote(self):
        self.request()
        offer=self.offer(limit=4)
        self.assertTrue(all(row["same_zone"] for row in offer["options"][:3]))
        self.assertFalse(offer["options"][3]["same_zone"])

    def test_cold_start_has_neutral_reliability(self):
        self.assertEqual(device_ranking.posterior(0,0),0.5)
        self.assertLess(device_ranking.posterior(2,8),device_ranking.posterior(8,8))

    def test_second_group_gets_waiting_turn(self):
        self.request()
        self.request("REQ-SECOND","TEAM-B",3221)
        self.assertEqual(self.offer("REQ-SECOND","OFFER-SECOND")["status"],"waiting_turn")

    def test_ranking_records_specific_removed_receiver(self):
        self.request()
        self.offer()
        equipment_desk.care(self.conn,{"device":"RX-N1","version":1,"state":"charging","charge":20})
        current=device_ranking.compare_offer(self.conn,{"offer":"OFF-MAIN"})
        self.assertEqual(current["removed"],[{"device":"RX-N1","reason":"device_not_ready"}])
        self.assertFalse(current["fresh"])

    def test_receiver_diversity_changes_close_tie(self):
        items=[{"device":"FIRST","score":1.2,"model":"same"},{"device":"SECOND","score":1.01,"model":"same"},
               {"device":"THIRD","score":1.0,"model":"different"}]
        self.assertEqual([row["device"] for row in device_ranking.with_diversity(items,3)],["FIRST","THIRD","SECOND"])

    def test_suppressed_zone_blocks_offer(self):
        self.request()
        event_map.set_zone_state(self.conn,{"event":MEETING,"zone":NORTH,"state":"blocked"})
        self.reject("route",device_ranking.propose,{"request":"REQ-MAIN","offer":"BLOCK","limit":3})
