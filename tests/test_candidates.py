"""Reach-wide readback and the immutable visit candidate roster."""
from unittest.mock import patch

from domain import candidates, facilities, hydrology, ramps, seed
from domain.fields import clock
from runtime import dispatch
from runtime.errors import BusinessError
from tests.desk import DeskTest


class ReadbackTests(DeskTest):
    def readback(self, **options):
        return candidates.readback(self.conn, seed.query(**options))

    def entry(self, packet, ramp):
        return next(item for item in packet["ramp_readback"] if item["ramp"] == ramp)

    def test_one_readback_covers_every_ramp_with_markers_pending_invalid_and_gaps(self):
        packet = self.readback(include_conditional=True)
        self.assertEqual([item["ramp"] for item in packet["ramp_readback"]],
                         ["R-CLEFT", "R-LANTERN", "R-SILL"])
        lantern = self.entry(packet, "R-LANTERN")
        self.assertTrue(lantern["usable"])
        self.assertEqual([p["report"] for p in lantern["facilities"]["pending_witnesses"]],
                         ["LANTERN-ACCESS"])
        sill = self.entry(packet, "R-SILL")
        self.assertEqual([p["report"] for p in sill["facilities"]["pending_witnesses"]], ["SILL-LOT"])
        multi = self.readback(required=["handrail", "parking"], include_conditional=True)
        self.assertEqual(self.entry(multi, "R-SILL")["facilities"]["missing"], ["parking"])

    def test_pending_witness_never_makes_a_ramp_usable(self):
        packet = self.readback(required=["handrail", "parking"], include_conditional=True)
        sill = self.entry(packet, "R-SILL")
        self.assertFalse(sill["usable"])
        self.assertEqual(sill["reason"], "required_capabilities_not_witnessed")
        self.assertTrue(any(p["report"] == "SILL-LOT"
                            for p in sill["facilities"]["pending_witnesses"]))

    def test_boat_mismatch_is_listed_with_an_explanation_instead_of_hidden(self):
        packet = self.readback(boat_class="canoe", include_conditional=True)
        sill = self.entry(packet, "R-SILL")
        self.assertFalse(sill["usable"])
        self.assertEqual(sill["reason"], "boat_class_unsupported")
        self.assertEqual(sill["detail"],
                         {"requested_boat": "canoe", "supported_boats": ["dinghy", "kayak"]})
        self.assertTrue(self.entry(packet, "R-LANTERN")["usable"])

    def test_water_mismatch_excludes_and_explains_the_ramp(self):
        packet = self.readback(water_min_mm=1500, water_max_mm=1600, include_conditional=True)
        lantern = self.entry(packet, "R-LANTERN")
        self.assertFalse(lantern["usable"])
        self.assertEqual(lantern["reason"], "water_outside_range")

    def test_conflicting_postings_keep_one_ruling_and_retain_the_other_as_evidence(self):
        blocked = seed.report("LANTERN-RAIL", report="RAIL-BLOCKED", witnessed_at="10:05:00",
                              filed_at="10:06:00", finding="blocked")
        facilities.submit(self.conn, blocked)
        facilities.approve(self.conn, seed.approval("RAIL-BLOCKED", at="10:14:00"))
        packet = self.readback(as_of=seed.instant("10:14:30"), include_conditional=True)
        lantern = self.entry(packet, "R-LANTERN")
        self.assertFalse(lantern["usable"])
        self.assertEqual(lantern["reason"], "required_capabilities_not_witnessed")
        handrail = [(item["report"], item["state"], item["ruling"])
                    for item in lantern["facilities"]["invalid_witnesses"]
                    if item["capability"] == "handrail"]
        self.assertEqual(handrail, [("RAIL-BLOCKED", "blocked", True),
                                    ("LANTERN-RAIL", "superseded", False)])

    def test_expired_posting_is_invalid_evidence_and_cannot_certify_a_capability(self):
        short = seed.report("LANTERN-RAIL", report="RAIL-SHORT", witnessed_at="10:05:00",
                            filed_at="10:06:00", valid_until="10:12:00")
        facilities.submit(self.conn, short)
        facilities.approve(self.conn, seed.approval("RAIL-SHORT", at="10:07:00"))
        packet = self.readback(as_of=seed.instant("10:12:30"), include_conditional=True)
        lantern = self.entry(packet, "R-LANTERN")
        self.assertFalse(lantern["usable"])
        self.assertIn("RAIL-SHORT", [item["report"] for item in lantern["facilities"]["invalid_witnesses"]])

    def test_roster_combines_usable_ramps_in_priority_order(self):
        packet = self.readback(include_conditional=True)
        self.assertEqual([item["ramp"] for item in packet["candidates"]], ["R-LANTERN", "R-SILL"])
        self.assertEqual([item["grade"] for item in packet["candidates"]],
                         ["verified", "conditional"])
        self.assertTrue(packet["candidates"][1]["needs_local_confirmation"])


class RosterTests(DeskTest):
    def issue(self, **options):
        return candidates.issue(self.conn, seed.query(**options))

    def inspect(self, key, at):
        return candidates.inspect(self.conn, {"roster": key, "as_of": seed.instant(at)})

    def test_issued_roster_freezes_candidates_and_their_evidence(self):
        record = self.issue(include_conditional=True)
        self.assertEqual(record["state"], "issued")
        self.assertEqual([item["ramp"] for item in record["candidates"]],
                         ["R-LANTERN", "R-SILL"])
        self.assertEqual(record["candidates"][0]["facility_reports"], ["LANTERN-RAIL"])
        self.assertEqual(record["valid_until"], seed.instant("10:20:00"))
        self.assertEqual(self.inspect(record["roster"], "10:19:00")["state"], "current")

    def test_late_sighting_for_another_capability_does_not_rewrite_or_recheck_roster(self):
        import json
        record = self.issue(include_conditional=True)
        before = json.loads(candidates.row_for(self.conn, record["roster"])["roster_body"])
        late = seed.report("LANTERN-LOT", report="LOT-LATE", witnessed_at="10:11:00",
                           filed_at="10:12:00")
        facilities.submit(self.conn, late)
        facilities.approve(self.conn, seed.approval("LOT-LATE", at="10:13:00"))
        view = self.inspect(record["roster"], "10:13:30")
        self.assertEqual(view["state"], "current")
        after = json.loads(candidates.row_for(self.conn, record["roster"])["roster_body"])
        self.assertEqual(before, after)

    def test_required_capability_drift_keeps_sheet_and_moves_it_to_recheck(self):
        import json
        record = self.issue(include_conditional=True)
        before = json.loads(candidates.row_for(self.conn, record["roster"])["roster_body"])
        blocked = seed.report("LANTERN-RAIL", report="RAIL-BLOCKED", witnessed_at="10:05:00",
                              filed_at="10:06:00", finding="blocked")
        facilities.submit(self.conn, blocked)
        facilities.approve(self.conn, seed.approval("RAIL-BLOCKED", at="10:14:00"))
        view = self.inspect(record["roster"], "10:14:30")
        self.assertEqual(view["state"], "recheck_required")
        self.assertEqual(json.loads(candidates.row_for(self.conn, record["roster"])["roster_body"]),
                         before)

    def test_water_certificate_replacement_retires_old_reading_but_retains_roster(self):
        record = self.issue(include_conditional=True)
        seed.correct(self.conn)
        view = self.inspect(record["roster"], "10:14:00")
        self.assertEqual(view["state"], "recheck_required")
        self.assertEqual(view["reason"], "water_certificate_replaced")
        self.assertEqual(candidates.row_for(self.conn, record["roster"])["roster"],
                         record["roster"])

    def test_worker_queues_recheck_without_rewriting_the_stored_roster(self):
        record = self.issue(include_conditional=True)
        seed.correct(self.conn)
        moment = clock({"at": seed.instant("10:15:00")}, "at")
        with patch("domain.candidates.now", return_value=moment):
            candidates.monitor(self.conn)
        review = candidates.queue(self.conn, {})["review"]
        self.assertEqual(review[0]["roster"], record["roster"])
        self.assertEqual(review[0]["reason"], "water_certificate_replaced")
        self.assertEqual(self.inspect(record["roster"], "10:16:00")["reason"],
                         "water_certificate_replaced")

    def test_no_candidate_roster_is_not_persisted(self):
        ramps.revise(self.conn, seed.ramp_profile("R-LANTERN", expected_revision=1,
                                                  effective_at="10:11:00", state="closed",
                                                  notice="Timber gate temporarily closed"))
        ramps.revise(self.conn, seed.ramp_profile("R-SILL", expected_revision=1,
                                                  effective_at="10:11:00", state="closed",
                                                  notice="Sill gate temporarily closed"))
        result = candidates.issue(self.conn, seed.query(as_of=seed.instant("10:12:00"),
                                                        include_conditional=True))
        self.assertEqual(result["state"], "no_candidates")
        self.assertEqual(self.conn.execute("SELECT count(*) FROM visit_rosters").fetchone()[0], 0)
        self.assertTrue(result["readback"])

    def test_viewer_cannot_issue_roster_but_can_read_back(self):
        body = seed.query(include_conditional=True)
        packet = dispatch.invoke("read-reach-facilities", body, "viewer", self.database)
        self.assertEqual(packet["candidate_count"], 2)
        with self.assertRaises(BusinessError) as failure:
            dispatch.invoke("issue-visit-roster", body, "viewer", self.database)
        self.assertEqual(failure.exception.status, 403)
