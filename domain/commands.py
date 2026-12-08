"""Observation collection, reach discovery and authenticated advisories."""
from domain import advisories, facilities, hydrology, ramps, search

ALL = ("viewer","operator","admin")
STAFF = ("operator","admin")
STEWARD = ("admin",)

OPERATIONS = {
    "register-reach":(ramps.register_reach,STEWARD),
    "publish-ramp-profile":(ramps.revise,STEWARD),
    "close-ramp-access":(ramps.close,STEWARD),
    "read-ramp-profile":(ramps.read_ramp,ALL),
    "ramp-profile-history":(ramps.profile_history,STAFF),
    "certify-gauge-datum":(hydrology.certify,STEWARD),
    "read-gauge-certificate":(hydrology.read_calibration,STAFF),
    "record-water-reading":(hydrology.record_level,STAFF),
    "inspect-water-reading":(hydrology.inspect_level,ALL),
    "water-observation-history":(hydrology.observation_history,STAFF),
    "compare-water-editions":(hydrology.compare_editions,STAFF),
    "submit-facility-witness":(facilities.submit,STAFF),
    "verify-facility-witness":(facilities.approve,STEWARD),
    "read-facility-index":(facilities.read_facilities,ALL),
    "pending-facility-witnesses":(facilities.pending,STAFF),
    "find-visit-ramps":(search.find,ALL),
    "issue-visit-advisory":(advisories.issue,STAFF),
    "read-visit-advisory":(advisories.inspect,ALL),
    "withdraw-visit-advisory":(advisories.withdraw,STEWARD),
    "visit-review-queue":(advisories.queue,STAFF),
}
NO_REPLAY = frozenset({
    "read-ramp-profile","ramp-profile-history","read-gauge-certificate","inspect-water-reading",
    "water-observation-history","compare-water-editions","read-facility-index",
    "pending-facility-witnesses","find-visit-ramps","issue-visit-advisory","read-visit-advisory","visit-review-queue",
})
worker_once = advisories.monitor
