"""Intersect certified facility postings and exact reach-datum water bands."""
import time

from domain import facilities, hydrology, ramps
from domain.fields import BOATS,CAPABILITIES,choice,choices,clock,code,fail,integer,stamp

FALLBACK_REASONS = frozenset({"no_reading","stale_reading"})
DEFAULT_BAND = (-15000,30000)


def request(conn,body):
    as_of = clock(body,"as_of") if body.get("as_of") is not None else int(time.time())
    reach = code(body,"reach")
    channel = ramps.reach(conn,reach)
    target = code(body,"ramp") if body.get("ramp") is not None else None
    boat = choice(body,"boat_class",BOATS)
    caps = choices({**body,"required":body.get("required",[])},"required",CAPABILITIES,allow_empty=True)
    conditionals = body.get("include_conditional",False)
    if type(conditionals) is not bool:
        fail("include_conditional must be a boolean")
    low = integer({**body,"water_min_mm":body.get("water_min_mm",DEFAULT_BAND[0])},"water_min_mm",*DEFAULT_BAND)
    high = integer({**body,"water_max_mm":body.get("water_max_mm",DEFAULT_BAND[1])},"water_max_mm",*DEFAULT_BAND)
    if low>high:
        fail("Requested water band has reversed limits","search_band",409)
    datum = code(body,"datum") if body.get("datum") is not None else channel["datum"]
    if datum!=channel["datum"]:
        fail("Search range must use this reach's registered datum","query_datum",409)
    cap = integer({**body,"limit":body.get("limit",15)},"limit",1,30)
    return {"as_of":as_of,"reach":reach,"ramp":target,"datum":datum,"boat_class":boat,"required":caps,
            "include_conditional":conditionals,"water_min_mm":low,"water_max_mm":high,"limit":cap}


def water_for(conn,ramp,query):
    moment = query["as_of"]
    primary = hydrology.water_proof(conn,ramp["primary_gauge"],ramp["reach"],moment)
    if primary["state"]=="usable":
        return primary,None
    alternate = ramp["alternate_gauge"]
    if not (query["include_conditional"] and alternate and primary["state"] in FALLBACK_REASONS):
        return primary,None
    backup = hydrology.water_proof(conn,alternate,ramp["reach"],moment)
    if backup["state"]!="usable":
        return {**primary,"alternate_issue":backup["state"]},None
    return backup,"primary_"+primary["state"]


def limits(ramp,query,water):
    lower = max(ramp["minimum_mm"],query["water_min_mm"])
    upper = min(ramp["maximum_mm"],query["water_max_mm"])
    if lower>upper or water["upper_mm"]<lower or water["lower_mm"]>upper:
        return None,"water_outside_range"
    if water["lower_mm"]<lower or water["upper_mm"]>upper:
        return None,"water_range_indeterminate"
    return {"minimum_mm":lower,"maximum_mm":upper,"margin_mm":min(water["lower_mm"]-lower,upper-water["upper_mm"])},None


def check_ramp(conn,ramp,query,inverted):
    key,revision = ramp["ramp"],ramp["revision"]
    if ramp["state"]=="closed":
        return None,{"reason":"ramp_closed","notice":ramp["notice"]}
    if ramp["state"]=="restricted" and not query["include_conditional"]:
        return None,{"reason":"ramp_restricted","notice":ramp["notice"]}
    all_caps = facilities.verified(conn,key,revision,query["as_of"])
    if inverted is not None and (key,revision) not in inverted:
        evidence = {cap:all_caps.get(cap,{}).get("state","unverified") for cap in query["required"]}
        return None,{"reason":"required_capabilities_not_witnessed","capabilities":evidence}
    if not all_caps or not any(proof["state"]=="available" for proof in all_caps.values()):
        return None,{"reason":"no_current_facility_witness"}
    water,alternate = water_for(conn,ramp,query)
    if water["state"]!="usable":
        return None,{"reason":water["state"],"water":water}
    band,reject = limits(ramp,query,water)
    if reject:
        return None,{"reason":reject,"water":water}
    warnings = [warning for warning in (alternate,"ramp_restricted" if ramp["state"]=="restricted" else None) if warning]
    return {
        "ramp":key,"revision":revision,"name":ramp["public_name"],"access_ref":ramp["access_ref"],
        "inspection_ref":ramp["inspection_ref"],"notice":ramp["notice"],
        "grade":"conditional" if warnings else "verified","needs_local_confirmation":bool(warnings),"warnings":warnings,
        "water":water,"band":band,"capabilities":[proof for proof in all_caps.values() if proof["state"]=="available"],
    },None


def priority(candidate):
    return (candidate["grade"]!="verified",-candidate["band"]["margin_mm"],
            -clock(candidate["water"],"measured_at"),candidate["ramp"])


def locate(conn,query):
    options = ramps.scope_at(conn,query["reach"],query["as_of"],query["boat_class"],query["ramp"])
    qualified,skipped = [],[]
    eligible = facilities.hard_matches(conn,query["required"],query["as_of"])
    if query["ramp"] and not options:
        skipped.append({"ramp":query["ramp"],"reason":"outside_requested_reach_or_boat_class"})
    for ramp in options:
        candidate,reason = check_ramp(conn,ramp,query,eligible)
        if candidate:
            qualified.append(candidate)
        else:
            skipped.append({"ramp":ramp["ramp"],"revision":ramp["revision"],**reason})
    return {
        "query":{**query,"as_of":stamp(query["as_of"]),"required":list(query["required"])},
        "results":sorted(qualified,key=priority)[:query["limit"]],
        "verified_count":sum(row["grade"]=="verified" for row in qualified),
        "conditional_count":sum(row["grade"]=="conditional" for row in qualified),
        "excluded":skipped[:30],
    }


def find(conn,body,role=None):
    return locate(conn,request(conn,body))
