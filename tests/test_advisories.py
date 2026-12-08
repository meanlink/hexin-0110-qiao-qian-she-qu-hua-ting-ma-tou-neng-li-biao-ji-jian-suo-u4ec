"""Recheckable route notes with certified source stamps."""
from unittest.mock import patch

from domain import advisories, facilities, hydrology, ramps, seed
from domain.fields import clock
from runtime import dispatch
from runtime.errors import BusinessError
from tests.desk import DeskTest


class AdvisoryTests(DeskTest):
    def test_current_advisory_persists_only_required_evidence(self):
        record = self.issue()
        self.assertEqual(record["state"],"issued")
        self.assertEqual(record["evidence"]["facility_reports"],["LANTERN-RAIL"])
        self.assertEqual(record["valid_until"],seed.instant("10:20:00"))
        self.assertEqual(self.recheck(record,"10:19:00")["state"],"current")

    def test_fallback_requires_local_check_and_issues_no_advisory(self):
        record = advisories.issue(self.conn,seed.query(ramp="R-SILL"))
        self.assertEqual(record["state"],"restricted_fallback")
        self.assertNotIn("advisory",record)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM visit_advisories").fetchone()[0],0)

    def test_future_closure_limits_advice_validity_before_water_expiry(self):
        ramps.revise(self.conn,seed.ramp_profile("R-LANTERN",expected_revision=1,effective_at="10:14:00",
                                                state="closed",notice="Restricted work starting at footpath"))
        record = self.issue()
        self.assertEqual(record["valid_until"],seed.instant("10:14:00"))
        self.assertEqual(self.recheck(record,"10:13:59")["state"],"current")
        self.assertEqual(self.recheck(record,"10:14:00")["reason"],"validity_elapsed")

    def test_correction_invalidates_old_advisory_even_before_expiry(self):
        record = self.issue()
        seed.correct(self.conn)
        alternate = self.recheck(record,"10:14:00")
        self.assertEqual(alternate["state"],"recheck_required")
        self.assertEqual(alternate["reason"],"water_outside_range")
        self.assertEqual(self.recheck(record,"10:11:00")["state"],"current")

    def test_same_water_band_with_new_current_input_still_reissues(self):
        record = self.issue()
        updated = seed.level("WATER-LANTERN",expected_edition=1,recorded_at="10:11:00",source_ref="STAFF-CASE-REVISED")
        hydrology.record_level(self.conn,updated)
        result = self.recheck(record,"10:12:00")
        self.assertEqual(result["reason"],"source_evidence_changed")
        self.assertNotIn("evidence",result)

    def test_required_witness_replaced_with_new_id_invalidates_advisory(self):
        record = self.issue()
        changed = seed.report("LANTERN-RAIL",report="RAIL-RECONFIRMED",witnessed_at="10:11:00",filed_at="10:12:00")
        facilities.submit(self.conn,changed)
        facilities.approve(self.conn,seed.approval("RAIL-RECONFIRMED",at="10:13:00"))
        result = self.recheck(record,"10:14:00")
        self.assertEqual(result["reason"],"facility_evidence_changed")

    def test_worker_marks_withdrawal_without_rewriting_saved_advisory(self):
        record = self.issue()
        advisories.withdraw(self.conn,{"advisory":record["advisory"],"as_of":seed.instant("10:13:00"),
                                       "reason":"Field contact withdrew observations"})
        with patch("domain.advisories.now",return_value=clock({"at":seed.instant("10:15:00")},"at")):
            advisories.monitor(self.conn)
        queue = advisories.queue(self.conn,{})["review"]
        self.assertEqual(queue[0]["reason"],"withdrawn")
        self.assertEqual(queue[0]["advisory"],record["advisory"])
        self.assertEqual(self.recheck(record,"10:12:00")["state"],"current")

    def test_public_query_cannot_issue_certificate(self):
        command = seed.query(ramp="R-LANTERN")
        response = dispatch.invoke("find-visit-ramps",command,"viewer",self.database)
        self.assertEqual(response["verified_count"],1)
        with self.assertRaises(BusinessError) as failure:
            dispatch.invoke("issue-visit-advisory",command,"viewer",self.database)
        self.assertEqual(failure.exception.status,403)
