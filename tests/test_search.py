"""Scoped capability intersections, exact water bands and degraded search."""
from domain import hydrology, ramps, seed
from runtime.errors import BusinessError
from tests.desk import DeskTest


class SearchTests(DeskTest):
    def test_verified_ranked_before_certified_alternate_only_result(self):
        packet = self.locate(include_conditional=True)
        self.assertEqual((packet["verified_count"],packet["conditional_count"]),(1,1))
        self.assertEqual([row["ramp"] for row in packet["results"]],["R-LANTERN","R-SILL"])
        alternate = packet["results"][1]
        self.assertTrue(alternate["needs_local_confirmation"])
        self.assertEqual(alternate["water"]["gauge"],"G-COMMON")
        self.assertEqual(alternate["warnings"],["primary_stale_reading"])

    def test_default_search_excludes_alternate_only_site(self):
        packet = self.locate()
        self.assertEqual([row["ramp"] for row in packet["results"]],["R-LANTERN"])
        self.assertIn("stale_reading",[row["reason"] for row in packet["excluded"]])

    def test_exact_requested_and_ramp_bounds_treat_uncertainty_as_whole_interval(self):
        match = self.locate(ramp="R-LANTERN",water_min_mm=1330,water_max_mm=1370)
        self.assertEqual(match["results"][0]["band"]["margin_mm"],0)
        miss = self.locate(ramp="R-LANTERN",water_min_mm=1331,water_max_mm=1370)
        self.assertFalse(miss["results"])
        self.assertEqual(miss["excluded"][0]["reason"],"water_range_indeterminate")

    def test_pending_parking_cannot_satisfy_multi_capability_request(self):
        packet = self.locate(required=["handrail","parking"],include_conditional=True)
        self.assertEqual([row["ramp"] for row in packet["results"]],["R-LANTERN"])
        sill = next(row for row in packet["excluded"] if row["ramp"]=="R-SILL")
        self.assertEqual(sill["capabilities"],{"handrail":"available","parking":"unverified"})

    def test_named_ramp_never_falls_back_to_other_reach_or_boat(self):
        self.assertFalse(self.locate(ramp="R-FERN",include_conditional=True)["results"])
        dinghy = self.locate(ramp="R-LANTERN",boat_class="dinghy",include_conditional=True)
        self.assertEqual(dinghy["excluded"][0]["reason"],"outside_requested_reach_or_boat_class")

    def test_query_datum_must_match_reach_for_numeric_window(self):
        with self.assertRaises(BusinessError) as failure:
            self.locate(datum="STAFF-ZERO")
        self.assertEqual(failure.exception.code,"query_datum")

    def test_calibration_replaced_refuses_alternate_confidence(self):
        hydrology.certify(self.conn,seed.calibrated("G-LANTERN",expected_revision=1,valid_from="10:11:00",offset_mm=140))
        packet = self.locate(ramp="R-LANTERN",as_of=seed.instant("10:12:00"),include_conditional=True)
        self.assertFalse(packet["results"])
        self.assertEqual(packet["excluded"][0]["reason"],"calibration_replaced")

    def test_source_alert_does_not_fallback_to_an_older_good_reading(self):
        alert = seed.level("WATER-LANTERN",observation="WATER-ALERT",measured_at="10:10:00",
                           recorded_at="10:11:00",quality="alert")
        hydrology.record_level(self.conn,alert)
        packet = self.locate(ramp="R-LANTERN",as_of=seed.instant("10:12:00"),include_conditional=True)
        self.assertFalse(packet["results"])
        self.assertEqual(packet["excluded"][0]["reason"],"reading_alert")

    def test_closed_ramp_has_no_exception_for_valid_water(self):
        ramps.revise(self.conn,seed.ramp_profile("R-LANTERN",expected_revision=1,effective_at="10:11:00",
                                                state="closed",notice="Timber gate temporarily closed"))
        packet = self.locate(ramp="R-LANTERN",as_of=seed.instant("10:11:00"),include_conditional=True)
        self.assertFalse(packet["results"])
        self.assertEqual(packet["excluded"][0]["reason"],"ramp_closed")
