"""Synthetic observations for a reproducible community launch desk replay."""
import json
from pathlib import Path

from domain import advisories, candidates, facilities, hydrology, ramps, search

FIXTURES = Path(__file__).resolve().parents[1]/"fixtures"
DAY = "2026-12-03"
CLOCK_KEYS = {"valid_from","effective_at","measured_at","recorded_at","witnessed_at","filed_at","valid_until","approved_at"}


def fixture(name):
    return json.loads((FIXTURES/name).read_text(encoding="utf-8"))


def instant(clock):
    return f"{DAY}T{clock}Z"


def times(body,overrides):
    return {key:instant(value) if key in CLOCK_KEYS and len(value)==8 else value
            for key,value in {**body,**overrides}.items()}


def calibrated(key,**changes):
    row = next(item for item in fixture("reach-map.json")["gauges"] if item["gauge"]==key)
    return times({"expected_revision":0,"valid_from":"08:00:00","status":"active",**row},changes)


def ramp_profile(key,**changes):
    row = next(item for item in fixture("reach-map.json")["ramps"] if item["ramp"]==key)
    return times({"expected_revision":0,"effective_at":"08:30:00","state":"open",
                  "inspection_ref":f"{key}-INSPECT-01","notice":"Morning access geometry recorded",**row},changes)


def level(key,**changes):
    row = next(item for item in fixture("visit-log.json")["readings"] if item["observation"]==key)
    return times({"expected_edition":0,"gauge_revision":1,"quality":"usable",**row},changes)


def report(ref,**changes):
    row = next(item for item in fixture("visit-log.json")["reports"] if item["report"]==ref)
    return times({"ramp_revision":1,"finding":"available","witness":"PATROL-JUNE","witnessed_at":"09:00:00",
                  "filed_at":"09:05:00","valid_until":"18:30:00",**row},changes)


def approval(ref, at="09:15:00", **changes):
    return {"report":ref,"approved_at":instant(at),"approval_ref":f"CHECK-{ref}",**changes}


def query(**overrides):
    return {"reach":"WILLOW-CHANNEL","boat_class":"kayak","datum":"RIVER-ZERO","required":["handrail"],
            "as_of":instant("10:10:00"),"water_min_mm":1300,"water_max_mm":1400,**overrides}


def seed(conn):
    data = fixture("reach-map.json")
    if not conn.execute("SELECT 1 FROM reaches LIMIT 1").fetchone():
        for channel in data["reaches"]:
            ramps.register_reach(conn,channel)
        for gauge in data["gauges"]:
            hydrology.certify(conn,calibrated(gauge["gauge"]))
        for profile in data["ramps"]:
            ramps.revise(conn,ramp_profile(profile["ramp"]))
        sightings = fixture("visit-log.json")
        for observation in sightings["readings"]:
            hydrology.record_level(conn,level(observation["observation"]))
        for item in sightings["reports"]:
            facilities.submit(conn,report(item["report"]))
            if not item.get("unverified"):
                facilities.approve(conn,approval(item["report"]))
    return {"community_group":data["program"],"field_replay_date":data["day"]}


def correct(conn):
    hydrology.certify(conn,calibrated("G-LANTERN",expected_revision=1,valid_from="10:12:00",
                      offset_mm=140,certificate="DATUM-LANTERN-2"))
    return hydrology.record_level(conn,level("WATER-LANTERN",expected_edition=1,gauge_revision=2,
                                  recorded_at="10:13:00",source_ref="LANTERN-CORRECTION"))


def demo(conn):
    criteria = query(include_conditional=True)
    hits = search.find(conn,criteria)
    issued = advisories.issue(conn,{**criteria,"ramp":"R-LANTERN"})
    deferred = advisories.issue(conn,{**criteria,"ramp":"R-SILL"})
    readback = candidates.readback(conn,criteria)
    roster = candidates.issue(conn,criteria)
    late = facilities_report_after_issue(conn)
    late_view = candidates.inspect(conn,{"roster":roster["roster"],"as_of":instant("10:13:30")})
    correct(conn)
    after = advisories.inspect(conn,{"advisory":issued["advisory"],"as_of":instant("10:14:00")})
    roster_after = candidates.inspect(conn,{"roster":roster["roster"],"as_of":instant("10:14:00")})
    return {"observed_ramps":hits,"notice":issued,"conditional":deferred,
            "reach_readback":readback,"roster":roster,"late_sighting":late,
            "roster_after_late_sighting":late_view,"corrected_datum":after,
            "roster_after_certificate":roster_after}


def facilities_report_after_issue(conn):
    """A sighting arriving after the roster is issued; it must never rewrite the sheet."""
    packet = report("LANTERN-LOT",report="LOT-LATE",witnessed_at="10:11:00",filed_at="10:12:00")
    facilities.submit(conn,packet)
    facilities.approve(conn,approval("LOT-LATE",at="10:13:00"))
    return {"report":"LOT-LATE","state":"approved_after_roster_issue"}
