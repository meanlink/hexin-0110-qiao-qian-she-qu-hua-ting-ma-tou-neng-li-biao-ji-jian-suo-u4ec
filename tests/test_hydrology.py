"""Canonical datum, freshness and guarded source updates."""
from domain import hydrology, seed
from runtime.errors import BusinessError
from tests.desk import DeskTest


class GaugeTests(DeskTest):
    def read(self,key="G-LANTERN",time="10:10:00",reach="WILLOW-CHANNEL"):
        return hydrology.inspect_level(self.conn,{"gauge":key,"reach":reach,"as_of":seed.instant(time)})

    def test_canonical_offset_and_uncertainty_keep_source_reference(self):
        proof = self.read()
        self.assertEqual(proof["datum"],"RIVER-ZERO")
        self.assertEqual(proof["reported_mm"],1300)
        self.assertEqual((proof["level_mm"],proof["lower_mm"],proof["upper_mm"]),(1350,1330,1370))
        self.assertEqual(proof["source_ref"],"LANTERN-STAFF-1000")

    def test_fresh_until_is_exclusive_at_measurement_based_deadline(self):
        self.assertEqual(self.read(time="10:19:59")["state"],"usable")
        stale = self.read(time="10:20:00")
        self.assertEqual(stale["state"],"stale_reading")
        self.assertEqual(stale["fresh_until"],seed.instant("10:20:00"))

    def test_gauge_wrong_reach_never_produces_canonical_level(self):
        proof = self.read(reach="FERN-INLET")
        self.assertEqual(proof["state"],"gauge_wrong_reach")
        self.assertNotIn("level_mm",proof)

    def test_mismatched_incoming_datum_rejected(self):
        bogus = seed.level("WATER-LANTERN",observation="WATER-WRONG",recorded_at="10:11:00",input_datum="RIVER-ZERO")
        with self.assertRaises(BusinessError) as failure:
            hydrology.record_level(self.conn,bogus)
        self.assertEqual(failure.exception.code,"reading_datum")
        self.assertIsNone(hydrology.latest_edition(self.conn,"WATER-WRONG"))

    def test_calibration_correction_does_not_reinterpret_old_observation(self):
        hydrology.certify(self.conn,seed.calibrated("G-LANTERN",expected_revision=1,valid_from="10:12:00",offset_mm=140))
        outdated = self.read(time="10:12:01")
        self.assertEqual(outdated["state"],"calibration_replaced")
        self.assertNotIn("level_mm",outdated)
        self.assertEqual(self.read(time="10:11:00")["level_mm"],1350)

    def test_reissued_observation_is_visible_only_after_recorded_clock(self):
        seed.correct(self.conn)
        before = self.read(time="10:12:59")
        after = self.read(time="10:13:00")
        self.assertEqual(before["state"],"calibration_replaced")
        self.assertEqual(after["gauge_revision"],2)
        self.assertEqual(after["reading_edition"],2)
        self.assertEqual(after["level_mm"],1440)

    def test_history_distinguishes_stale_certificate_from_corrected_proof(self):
        seed.correct(self.conn)
        body = {"observation":"WATER-LANTERN","as_of":seed.instant("10:14:00")}
        rows = hydrology.observation_history(self.conn,body)["visible_editions"]
        self.assertEqual([row["edition"] for row in rows],[2,1])
        self.assertEqual([row["matches_calibration"] for row in rows],[True,False])
        self.assertEqual({row["measured_at"] for row in rows},{seed.instant("10:00:00")})

    def test_source_correction_preserves_original_measurement_timestamp(self):
        update = seed.level("WATER-LANTERN",expected_edition=1,measured_at="10:01:00",recorded_at="10:14:00")
        with self.assertRaisesRegex(BusinessError,"retains original"):
            hydrology.record_level(self.conn,update)

    def test_same_datum_cannot_have_arbitrary_datum_offset(self):
        update = seed.calibrated("G-SILL",expected_revision=1,valid_from="10:11:00",offset_mm=2)
        with self.assertRaisesRegex(BusinessError,"identical datum"):
            hydrology.certify(self.conn,update)

    def test_edition_comparison_separates_calibration_change_from_raw_measurement(self):
        seed.correct(self.conn)
        review = hydrology.compare_editions(self.conn,{"observation":"WATER-LANTERN","before":1,"after":2})
        self.assertEqual(review["raw_delta_mm"],0)
        self.assertEqual(review["calibration_delta_mm"],90)
        self.assertEqual(review["canonical_delta_mm"],90)
        self.assertEqual(review["before"]["water_band_mm"],[1330,1370])
        self.assertEqual(review["after"]["water_band_mm"],[1420,1460])
        self.assertEqual(review["after"]["certificate"],"DATUM-LANTERN-2")
