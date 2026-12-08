"""Write versioned visit advisories with source-bound deadlines and rechecks."""
import json
from secrets import token_hex
import time

from domain import search
from domain.fields import clock,code,fail,stamp,text


def now():
    return int(time.time())


def encode(item):
    return json.dumps(item,ensure_ascii=False,separators=(",",":"),sort_keys=True)


def row_for(conn,key):
    row = conn.execute("SELECT * FROM visit_advisories WHERE advisory=?",(key,)).fetchone()
    if not row:
        fail("Unknown ramp visit advisory","advisory_missing",404)
    return dict(row)


def snapshot_key(hit,requested):
    proof = [item for item in hit["capabilities"] if not requested or item["capability"] in requested]
    return {"inspection_ref":hit["inspection_ref"],"water_source":hit["water"]["source_ref"],
            "gauge_certificate":hit["water"]["certificate"],"facility_reports":[item["report"] for item in proof],
            "reach_datum":hit["water"]["datum"],"water_interval":[hit["water"]["lower_mm"],hit["water"]["upper_mm"]]}


def future_ends(conn,hit,query):
    ramp_time = conn.execute(
        "SELECT min(effective_at) FROM ramp_revisions WHERE ramp=? AND effective_at>?",(hit["ramp"],query["as_of"]),
    ).fetchone()[0]
    gauge_time = conn.execute(
        "SELECT min(valid_from) FROM gauge_calibrations WHERE gauge=? AND valid_from>?",
        (hit["water"]["gauge"],query["as_of"]),
    ).fetchone()[0]
    slots = ",".join("?" for _ in query["required"])
    scope = f"AND capability IN ({slots})" if slots else ""
    witness_time = conn.execute(
        "SELECT min(approved_at) FROM facility_postings WHERE ramp=? AND ramp_revision=? "
        f"AND approved_at>? {scope}",(hit["ramp"],hit["revision"],query["as_of"],*query["required"]),
    ).fetchone()[0]
    return [deadline for deadline in (ramp_time,gauge_time,witness_time) if deadline]


def enclosing_expiry(conn,hit,query):
    proofs = [item for item in hit["capabilities"] if not query["required"] or item["capability"] in query["required"]]
    deadlines = [
        query["as_of"] + 30*60,
        clock(hit["water"],"fresh_until"),
        *(clock(item,"valid_until") for item in proofs),
        *future_ends(conn,hit,query),
    ]
    return min(deadlines)


def issue(conn,body,role=None):
    ramp = code(body,"ramp")
    query = search.request(conn,{**body,"ramp":ramp,"include_conditional":True})
    filtered = search.locate(conn,query)
    first = next(iter(filtered["results"]),None)
    stamp_data = {"ramp":ramp,"as_of":stamp(query["as_of"])}
    if not first:
        return {**stamp_data,"state":"ineligible","reasons":filtered["excluded"]}
    if first["grade"]!="verified":
        return {**stamp_data,"state":"restricted_fallback","warnings":first["warnings"]}
    deadline = enclosing_expiry(conn,first,query)
    reference = "VISIT-"+token_hex(10).upper()
    status = snapshot_key(first,query["required"])
    water = first["water"]
    conn.execute(
        "INSERT INTO visit_advisories VALUES(?,?,?,?,?,?,?,?,?,?)",
        (reference,ramp,first["revision"],water["gauge"],water["gauge_revision"],water["reading_sequence"],
         query["as_of"],deadline,encode(query),encode(status)),
    )
    return {**stamp_data,"advisory":reference,"state":"issued","valid_until":stamp(deadline),
            "ramp_revision":first["revision"],"evidence":status}


def active_rejection(conn,record,as_of):
    if as_of<record["inspected_at"]:
        return "before_inspection"
    withdrawn = conn.execute("SELECT at FROM advisory_withdrawals WHERE advisory=?",(record["advisory"],)).fetchone()
    if withdrawn and withdrawn["at"]<=as_of:
        return "withdrawn"
    if as_of>=record["valid_until"]:
        return "validity_elapsed"
    search_input = json.loads(record["query_body"])
    response = search.locate(conn,{**search_input,"as_of":as_of})
    top = next(iter(response["results"]),None)
    if not top or top["grade"]!="verified":
        return response["excluded"][0]["reason"] if response["excluded"] else "verified_status_lost"
    new_input = (top["revision"],top["water"]["gauge"],top["water"]["gauge_revision"],top["water"]["reading_sequence"])
    if new_input!=tuple(record[name] for name in ("ramp_revision","gauge","gauge_revision","reading_sequence")):
        return "source_evidence_changed"
    if snapshot_key(top,search_input["required"])!=json.loads(record["certificate_body"]):
        return "facility_evidence_changed"
    return None


def inspect(conn,body,role=None):
    key = code(body,"advisory")
    as_of = clock(body,"as_of") if body.get("as_of") is not None else now()
    record = row_for(conn,key)
    cause = active_rejection(conn,record,as_of)
    summary = {"advisory":key,"ramp":record["ramp"],"inspected_at":stamp(record["inspected_at"]),
               "valid_until":stamp(record["valid_until"])}
    if cause:
        return {**summary,"state":"recheck_required","reason":cause}
    return {**summary,"state":"current","ramp_revision":record["ramp_revision"],
            "evidence":json.loads(record["certificate_body"])}


def withdraw(conn,body,role=None):
    key = code(body,"advisory")
    record = row_for(conn,key)
    note = text(body,"reason",low=12)
    current = clock(body,"as_of") if body.get("as_of") is not None else now()
    if current<record["inspected_at"]:
        fail("Withdrawal clock precedes the visit inspection","withdraw_before_issue",409)
    conn.execute("INSERT INTO advisory_withdrawals VALUES(?,?,?)",(key,current,note))
    return {"advisory":key,"state":"withdrawn","withdrawn_at":stamp(current),"notice":note}


def monitor(conn):
    at = now()
    rows = conn.execute(
        "SELECT a.* FROM visit_advisories a LEFT JOIN visit_review_queue q USING(advisory) "
        "WHERE q.advisory IS NULL AND a.inspected_at<=? ORDER BY a.valid_until LIMIT 100",(at,),
    ).fetchall()
    for row in rows:
        reason = active_rejection(conn,dict(row),at)
        if reason:
            conn.execute("INSERT INTO visit_review_queue VALUES(?,?,?)",(row["advisory"],at,reason))


def queue(conn,body,role=None):
    packet = [dict(row) for row in conn.execute(
        "SELECT * FROM visit_review_queue ORDER BY detected_at DESC,advisory LIMIT 50",
    )]
    return {"review":[{**row,"detected_at":stamp(row["detected_at"])} for row in packet]}
