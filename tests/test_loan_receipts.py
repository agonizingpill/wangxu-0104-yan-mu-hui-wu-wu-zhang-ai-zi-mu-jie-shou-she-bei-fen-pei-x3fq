from domain import (device_ranking, equipment_desk, group_book, loan_desk,
                    loan_receipts)
from domain.seed import MEETING
from runtime.dispatch import invoke
from runtime.errors import BusinessError
from runtime.storage import connect

from tests.support import DeskCase


class ReceiptTest(DeskCase):
    def setUp(self):
        super().setUp()
        self.request()
        self.offer()

    def filing(self, reservation="SIGN-MAIN-01", receipt="RCPT-1", version=1, usable=True):
        return loan_receipts.file_receipt(self.conn, {
            "receipt": receipt, "reservation": reservation, "version": version, "usable": usable,
        })

    def collect(self, reservation="SIGN-MAIN-01", **changes):
        return self.visit(loan_desk.reservation(self.conn, reservation), **changes)

    def test_receipt_waits_for_signout_before_becoming_a_sample(self):
        self.reserve()
        signed_out = loan_desk.reservation(self.conn, "SIGN-MAIN-01")
        self.assertEqual(signed_out["state"], "reserved")
        result = self.filing(reservation="SIGN-MAIN-01")
        self.assertFalse(result["sampled"])
        self.assertTrue(result["waiting_for_signout"])
        self.assertEqual(equipment_desk.receipt_votes(self.conn, MEETING), {})
        self.collect()
        self.assertEqual(equipment_desk.receipt_votes(self.conn, MEETING), {("LINEN", "display"): (1, 1)})

    def test_cancelled_borrowing_is_never_sampled(self):
        self.reserve()
        self.filing()
        loan_desk.cancel(self.conn, {"request": "REQ-MAIN", "reason": "no_show", "at": 3605,
                                     "reference": "VOID"})
        self.assertEqual(equipment_desk.receipt_votes(self.conn, MEETING), {})
        outlook = loan_receipts.outlook(self.conn, "SIGN-MAIN-01")
        self.assertFalse(outlook["sampled"])
        self.assertIsNone(outlook["effective"])
        ledger = loan_receipts.ledger(self.conn, {"event": MEETING})
        self.assertTrue(all(not row["sampled"] for row in ledger["borrowings"]))
        self.assertEqual(ledger["models"][0]["receipt_votes"], 0)

    def test_highest_version_wins_for_one_borrowing(self):
        self.reserve()
        self.collect()
        self.filing(version=1, usable=True)
        self.filing("SIGN-MAIN-01", "RCPT-2", version=2, usable=True)
        self.filing("SIGN-MAIN-01", "RCPT-3", version=3, usable=False)
        self.assertEqual(equipment_desk.receipt_votes(self.conn, MEETING), {("LINEN", "display"): (0, 1)})
        effective = loan_receipts.effective(self.conn, "SIGN-MAIN-01")
        self.assertEqual((effective["receipt"], effective["version"]), ("RCPT-3", 3))

    def test_late_retry_of_superseded_version_adds_no_vote(self):
        self.reserve()
        self.collect()
        self.filing(version=1, usable=False)
        self.filing("SIGN-MAIN-01", "RCPT-2", version=2, usable=True)
        retry = loan_receipts.file_receipt(self.conn, {
            "receipt": "RCPT-3", "reservation": "SIGN-MAIN-01", "version": 1, "usable": False,
        })
        self.assertEqual(retry["outcome"], "superseded")
        self.assertEqual(retry["effective"]["receipt"], "RCPT-2")
        self.assertEqual(equipment_desk.receipt_votes(self.conn, MEETING), {("LINEN", "display"): (1, 1)})
        effective = loan_receipts.effective(self.conn, "SIGN-MAIN-01")
        self.assertEqual(effective["receipt"], "RCPT-2")

    def test_withdrawal_drops_a_vote_and_restores_the_previous_version(self):
        self.reserve()
        self.collect()
        self.filing(version=1, usable=True)
        self.filing("SIGN-MAIN-01", "RCPT-2", version=2, usable=False)
        self.assertEqual(equipment_desk.receipt_votes(self.conn, MEETING), {("LINEN", "display"): (0, 1)})
        outcome = loan_receipts.withdraw_receipt(self.conn, {"receipt": "RCPT-2"})
        self.assertEqual(outcome["outcome"], "withdrawn")
        self.assertEqual(equipment_desk.receipt_votes(self.conn, MEETING), {("LINEN", "display"): (1, 1)})
        withdrawn = loan_receipts.outlook(self.conn, "SIGN-MAIN-01")
        self.assertTrue(withdrawn["sampled"])
        self.assertEqual(withdrawn["effective"]["receipt"], "RCPT-1")

    def test_withdrawal_can_be_corrected_by_filing_the_same_version_again(self):
        self.reserve()
        self.collect()
        self.filing(version=1, usable=False)
        loan_receipts.withdraw_receipt(self.conn, {"receipt": "RCPT-1"})
        self.assertEqual(equipment_desk.receipt_votes(self.conn, MEETING), {})
        again = self.filing(version=1, usable=False)
        self.assertEqual(again["outcome"], "reinstated")
        self.assertEqual(equipment_desk.receipt_votes(self.conn, MEETING), {("LINEN", "display"): (0, 1)})

    def test_same_version_different_judgement_conflicts(self):
        self.reserve()
        self.collect()
        self.filing(usable=True)
        self.reject("different outcomes", loan_receipts.file_receipt,
                    {"receipt": "RCPT-1", "reservation": "SIGN-MAIN-01", "version": 1, "usable": False})

    def test_second_receipt_on_the_same_version_conflicts(self):
        self.reserve()
        self.collect()
        self.filing(version=2, usable=True)
        self.reject("already claims", loan_receipts.file_receipt,
                    {"receipt": "RCPT-OTHER", "reservation": "SIGN-MAIN-01", "version": 2, "usable": False})

    def test_unchanged_tally_revision_still_moves_the_evidence_stamp(self):
        self.reserve()
        self.collect()
        self.filing(version=1, usable=True)
        later = self.request("REQ-SECOND", "TEAM-B", 3220, 2, 1)
        before = self.offer("REQ-SECOND", "OFF-SECOND")
        self.assertEqual(before["status"], "ready")
        revised = self.filing("SIGN-MAIN-01", "RCPT-2", version=2, usable=True)
        self.assertEqual(revised["outcome"], "revised")
        self.assertEqual(equipment_desk.receipt_votes(self.conn, MEETING), {("LINEN", "display"): (1, 1)})
        after = self.offer("REQ-SECOND", "OFF-SECOND-2")
        self.assertNotEqual(before["snapshot"], after["snapshot"])

    def test_revision_marks_issuing_offers_stale_without_reordering_queue(self):
        self.reserve()
        self.collect()
        self.filing(version=1, usable=True)
        later = self.request("REQ-SECOND", "TEAM-B", 3220, 2, 1)
        self.offer("REQ-SECOND", "OFF-SECOND")
        queue_before = group_book.queue(self.conn, {"session": later["session"]})
        revised = self.filing("SIGN-MAIN-01", "RCPT-2", version=2, usable=True)
        self.assertIn("OFF-SECOND", [row["offer"] for row in revised["stale_offers"]])
        comparison = device_ranking.compare_offer(self.conn, {"offer": "OFF-SECOND"})
        self.assertFalse(comparison["fresh"])
        self.assertEqual(comparison["queue_head"], "REQ-SECOND")
        self.assertEqual(group_book.queue(self.conn, {"session": later["session"]}), queue_before)

    def test_new_reservation_keeps_the_sample_version_at_signing(self):
        self.reserve()
        self.collect()
        self.filing(version=1, usable=True)
        signed = loan_desk.reservation(self.conn, "SIGN-MAIN-01")
        stamp = signed["evidence_snapshot"]
        self.assertIsNotNone(stamp)
        self.filing("SIGN-MAIN-01", "RCPT-2", version=2, usable=False)
        self.assertEqual(loan_desk.reservation(self.conn, "SIGN-MAIN-01")["evidence_snapshot"], stamp)
        self.assertNotEqual(loan_desk.evidence_stamp(self.conn, {"event": MEETING}), stamp)

    def test_votes_are_reported_per_model_by_the_ranking_endpoint(self):
        self.reserve()
        self.collect()
        self.filing(version=1, usable=True)
        self.request("REQ-SECOND", "TEAM-B", 3220, 2, 1)
        offer = self.offer("REQ-SECOND", "OFF-SECOND")
        linen = next(row for row in offer["votes"] if row["model"] == "LINEN")
        self.assertEqual(linen["mode"], "display")
        self.assertEqual(linen["receipt_votes"], 1)
        self.assertEqual(linen["samples"], self.seed_observation_count("LINEN") + 1)
        ledger = loan_receipts.ledger(self.conn, {"event": MEETING})
        self.assertEqual(ledger["models"], offer["votes"])

    def seed_observation_count(self, model):
        return equipment_desk.observation_votes(self.conn, MEETING)[(model, "display")][1]

    def test_revision_settled_first_blocks_reservation_on_the_old_offer(self):
        self.reserve()
        self.collect()
        self.filing(version=1, usable=True)
        self.request("REQ-SECOND", "TEAM-B", 3220, 2, 1)
        old = self.offer("REQ-SECOND", "OFF-OLD")
        self.assertEqual(old["status"], "ready")
        self.filing("SIGN-MAIN-01", "RCPT-2", version=2, usable=False)
        with self.assertRaisesRegex(BusinessError, "Refresh"):
            loan_desk.reserve(self.conn, {
                "request": "REQ-SECOND", "offer": "OFF-OLD", "signature": "SIGN-SECOND",
                "devices": [row["device"] for row in old["options"][:2]],
            })
        fresh = self.offer("REQ-SECOND", "OFF-NEW")
        self.assertNotEqual(fresh["snapshot"], old["snapshot"])
        loan_desk.reserve(self.conn, {
            "request": "REQ-SECOND", "offer": "OFF-NEW", "signature": "SIGN-SECOND",
            "devices": [row["device"] for row in fresh["options"][:2]],
        })
        self.assertEqual(loan_desk.reservation(self.conn, "SIGN-SECOND-01")["state"], "reserved")

    def test_receipt_commands_are_dispatched_and_replay_safely(self):
        self.reserve()
        self.collect()
        self.conn.commit()
        review = invoke("record-receipt", {"receipt": "HTTP-1", "reservation": "SIGN-MAIN-01",
                                           "version": 1, "usable": True}, "operator", self.path, "receipt-key")
        repeated = invoke("record-receipt", {"receipt": "HTTP-1", "reservation": "SIGN-MAIN-01",
                                             "version": 1, "usable": True}, "operator", self.path, "receipt-key")
        self.assertEqual(review, repeated)
        with self.assertRaisesRegex(BusinessError, "different body"):
            invoke("record-receipt", {"receipt": "HTTP-1", "reservation": "SIGN-MAIN-01",
                                      "version": 1, "usable": False}, "operator", self.path, "receipt-key")
        with connect(self.path) as database:
            self.assertEqual(loan_receipts.receipt(database, "HTTP-1")["version"], 1)
