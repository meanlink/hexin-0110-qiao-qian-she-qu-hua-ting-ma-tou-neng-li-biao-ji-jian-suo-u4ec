"""Ramp scope checks and revision activation."""
from domain import ramps, seed
from domain.fields import clock
from runtime.errors import BusinessError
from tests.desk import DeskTest


class RampTests(DeskTest):
    def test_cannot_publish_gauge_from_neighboring_reach(self):
        update = seed.ramp_profile("R-LANTERN",expected_revision=1,effective_at="10:15:00",primary_gauge="G-FERN")
        with self.assertRaises(BusinessError) as failure:
            ramps.revise(self.conn,update)
        self.assertEqual(failure.exception.code,"foreign_gauge")
        self.assertEqual(ramps.details(self.conn,"R-LANTERN")["revision"],1)

    def test_cannot_name_same_gauge_as_alternate(self):
        update = seed.ramp_profile("R-LANTERN",expected_revision=1,effective_at="10:15:00",alternate_gauge="G-LANTERN")
        with self.assertRaisesRegex(BusinessError,"independent gauge"):
            ramps.revise(self.conn,update)

    def test_basin_identity_cannot_move_at_same_ramp_code(self):
        update = seed.ramp_profile("R-LANTERN",expected_revision=1,effective_at="10:15:00",reach="FERN-INLET",
                                  primary_gauge="G-FERN",alternate_gauge=None)
        with self.assertRaises(BusinessError) as failure:
            ramps.revise(self.conn,update)
        self.assertEqual(failure.exception.code,"ramp_identity")

    def test_site_operating_window_cannot_have_reversed_bounds(self):
        update = seed.ramp_profile("R-LANTERN",expected_revision=1,effective_at="10:15:00",
                                  minimum_mm=1700,maximum_mm=1200)
        with self.assertRaises(BusinessError) as failure:
            ramps.revise(self.conn,update)
        self.assertEqual(failure.exception.code,"ramp_bounds")

    def test_scheduled_closure_applies_only_at_effective_clock(self):
        update = seed.ramp_profile("R-LANTERN",expected_revision=1,effective_at="10:17:00",state="closed",
                                  notice="Walkway closed after broken boards")
        ramps.revise(self.conn,update)
        early = ramps.read_ramp(self.conn,{"ramp":"R-LANTERN","as_of":seed.instant("10:16:00")})
        late = ramps.read_ramp(self.conn,{"ramp":"R-LANTERN","as_of":seed.instant("10:17:00")})
        self.assertEqual((early["revision"],early["state"]),(1,"open"))
        self.assertEqual((late["revision"],late["state"]),(2,"closed"))

    def test_profile_history_marks_one_live_version(self):
        ramps.revise(self.conn,seed.ramp_profile("R-LANTERN",expected_revision=1,effective_at="10:15:00"))
        data = ramps.profile_history(self.conn,{"ramp":"R-LANTERN","as_of":seed.instant("10:10:00")})
        self.assertEqual(data["current_revision"],1)
        self.assertEqual([row["scheduled"] for row in data["history"]],[True,False])
        self.assertEqual([row["effective_in_view"] for row in data["history"]],[False,True])

    def test_scope_only_admits_reach_and_current_boat_aperture(self):
        time = clock(seed.query(),"as_of")
        candidates = ramps.scope_at(self.conn,"WILLOW-CHANNEL",time,"dinghy")
        self.assertEqual([row["ramp"] for row in candidates],["R-SILL"])

    def test_closure_action_copies_confirmed_geometry_and_boat_limits(self):
        response = ramps.close(self.conn,{"ramp":"R-LANTERN","expected_revision":1,"effective_at":seed.instant("10:13:00"),
                                          "inspection_ref":"PATROL-CLOSURE","reason":"Lower tread displaced at the west rail"})
        self.assertEqual(response["revision"],2)
        self.assertEqual(response["state"],"closed")
        self.assertEqual(response["boats"],["canoe","kayak"])
        self.assertEqual((response["minimum_mm"],response["maximum_mm"]),(1200,1600))
        self.assertEqual(response["primary_gauge"],"G-LANTERN")
