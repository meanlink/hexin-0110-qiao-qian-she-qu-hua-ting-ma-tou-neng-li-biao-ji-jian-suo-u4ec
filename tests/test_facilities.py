"""Independent inspection approval and live capability posting history."""
from domain import facilities, ramps, seed
from domain.fields import clock
from runtime.errors import BusinessError
from tests.desk import DeskTest


class FacilityTests(DeskTest):
    def at(self,key,clock_text):
        return facilities.read_facilities(self.conn,{"ramp":key,"as_of":seed.instant(clock_text)})["capabilities"]

    def test_pending_report_does_not_advertise_capability(self):
        view = self.at("R-LANTERN","10:10:00")
        self.assertNotIn("public-access",view)
        pending = facilities.pending(self.conn,{"ramp":"R-LANTERN"})["pending"]
        self.assertEqual(pending[0]["report"],"LANTERN-ACCESS")

    def test_approval_cannot_precede_report_filing(self):
        with self.assertRaises(BusinessError) as failure:
            facilities.approve(self.conn,seed.approval("LANTERN-ACCESS",at="09:04:59"))
        self.assertEqual(failure.exception.code,"facility_review_window")
        self.assertNotIn("public-access",self.at("R-LANTERN","10:10:00"))

    def test_intersection_uses_all_verified_requested_properties(self):
        at = clock(seed.query(),"as_of")
        matching = facilities.hard_matches(self.conn,("handrail","parking"),at)
        self.assertEqual(matching,{("R-LANTERN",1)})
        self.assertIn(("R-SILL",1),facilities.hard_matches(self.conn,("handrail",),at))

    def test_new_blocked_inspection_removes_conflicting_older_assertion(self):
        payload = seed.report("LANTERN-RAIL",report="RAIL-BLOCKED",witnessed_at="10:05:00",
                              filed_at="10:06:00",finding="blocked")
        facilities.submit(self.conn,payload)
        facilities.approve(self.conn,seed.approval("RAIL-BLOCKED",at="10:12:00"))
        old,new = self.at("R-LANTERN","10:11:00"),self.at("R-LANTERN","10:12:00")
        self.assertEqual(old["handrail"]["state"],"available")
        self.assertEqual(new["handrail"]["state"],"blocked")

    def test_expired_newer_posting_cannot_fall_back_to_old_proof(self):
        updated = seed.report("LANTERN-RAIL",report="RAIL-SHORT",witnessed_at="10:05:00",
                              filed_at="10:06:00",valid_until="10:12:00")
        facilities.submit(self.conn,updated)
        facilities.approve(self.conn,seed.approval("RAIL-SHORT",at="10:07:00"))
        proof = self.at("R-LANTERN","10:12:00")["handrail"]
        self.assertEqual(proof["report"],"RAIL-SHORT")
        self.assertEqual(proof["state"],"witness_expired")
        at = clock(seed.query(as_of=seed.instant("10:12:00")),"as_of")
        self.assertNotIn(("R-LANTERN",1),facilities.hard_matches(self.conn,("handrail",),at))

    def test_older_witness_cannot_overwrite_confirmed_posting(self):
        visited = seed.report("LANTERN-RAIL",report="RAIL-OLD",witnessed_at="08:46:00",filed_at="10:06:00")
        facilities.submit(self.conn,visited)
        with self.assertRaisesRegex(BusinessError,"newer witnessed"):
            facilities.approve(self.conn,seed.approval("RAIL-OLD",at="10:10:00"))

    def test_field_report_does_not_carry_over_to_new_layout(self):
        ramps.revise(self.conn,seed.ramp_profile("R-LANTERN",expected_revision=1,effective_at="10:11:00"))
        self.assertEqual(self.at("R-LANTERN","10:12:00"),{})
        with self.assertRaises(BusinessError) as failure:
            facilities.approve(self.conn,seed.approval("LANTERN-ACCESS",at="10:12:00"))
        self.assertEqual(failure.exception.code,"report_superseded")
