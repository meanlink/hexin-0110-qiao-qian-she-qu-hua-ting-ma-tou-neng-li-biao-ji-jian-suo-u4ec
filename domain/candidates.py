"""Reach-wide facility readback and the immutable visit candidate roster.

A readback returns, for every ramp on a reach at one point in time: the capability
markings that can actually be relied on, the witness reports still awaiting review,
the certified findings that no longer rule a decision, and the missing required
capabilities. The usable ramps are folded into one visit candidate roster.

Pending and invalid witnesses never make a ramp usable. When two certified findings
conflict for one capability, only the latest witnessed posting rules; the older one
stays in the readback as superseded evidence. An issued roster is a frozen snapshot:
later sightings never rewrite it, and when a water certificate is replaced the stored
roster is retained and moved to the recheck queue.
"""
import json
from secrets import token_hex
import time

from domain import facilities, ramps, search
from domain.fields import clock, code, fail, stamp

# Reasons that describe a ramp the desk can see but cannot put on the candidate roster.
BOAT_MISMATCH = "boat_class_unsupported"


def now():
    return int(time.time())


def request(conn, body):
    return search.request(conn, body)


def facility_ledger(conn, ramp, as_of, required):
    ledger_items = facilities.ledger(conn, ramp["ramp"], ramp["revision"], as_of)
    pending_items = facilities.pending_witnesses(conn, ramp["ramp"], ramp["revision"])
    invalid = [item for item in ledger_items if item["state"] in ("absent", "blocked", "witness_expired", "superseded")]
    return {
        "available": [item for item in ledger_items
                      if item["ruling"] and item["state"] == "available"],
        "pending_witnesses": pending_items,
        "invalid_witnesses": invalid,
        "missing": facilities.missing_capabilities(ledger_items, required),
    }


def readback(conn, body, role=None):
    query = request(conn, body)
    profiles = ramps.scope_reach(conn, query["reach"], query["as_of"])
    eligible = facilities.hard_matches(conn, query["required"], query["as_of"])
    entries, candidates = [], []
    for ramp in profiles:
        key = ramp["ramp"]
        ledger = facility_ledger(conn, ramp, query["as_of"], query["required"])
        entry = {
            "ramp": key,
            "revision": ramp["revision"],
            "name": ramp["public_name"],
            "access_ref": ramp["access_ref"],
            "state": ramp["state"],
            "boats": ramp["boats"],
            "facilities": ledger,
        }
        if query["boat_class"] not in ramp["boats"]:
            entry["usable"] = False
            entry["reason"] = BOAT_MISMATCH
            entry["detail"] = {"requested_boat": query["boat_class"], "supported_boats": ramp["boats"]}
            entries.append(entry)
            continue
        candidate, reason = search.check_ramp(conn, ramp, query, eligible)
        if candidate is None:
            entry["usable"] = False
            entry["reason"] = reason["reason"]
            if "water" in reason:
                entry["water"] = reason["water"]
            if "capabilities" in reason:
                entry["capability_evidence"] = reason["capabilities"]
            if reason["reason"] in ("ramp_closed", "ramp_restricted"):
                entry["notice"] = reason["notice"]
            entries.append(entry)
            continue
        entry["usable"] = True
        entry["grade"] = candidate["grade"]
        entry["needs_local_confirmation"] = candidate["needs_local_confirmation"]
        entry["warnings"] = candidate["warnings"]
        entry["water"] = candidate["water"]
        entry["band"] = candidate["band"]
        entries.append(entry)
        candidates.append({**candidate, "facilities": ledger})
    ranked = sorted(candidates, key=search.priority)[:query["limit"]]
    return {
        "query": {**query, "as_of": stamp(query["as_of"]), "required": list(query["required"])},
        "candidates": ranked,
        "ramp_readback": sorted(entries, key=lambda item: item["ramp"]),
        "candidate_count": len(ranked),
        "unusable_count": sum(1 for item in entries if not item["usable"]),
    }


def roster_snapshot(packet):
    """Frozen evidence kept inside the roster; later sightings never alter this.

    Only the capabilities the visit required are bound; unrelated facility sightings
    arriving after issue do not touch the roster.
    """
    required = set(packet["query"]["required"])
    return [{
        "ramp": item["ramp"],
        "revision": item["revision"],
        "grade": item["grade"],
        "inspection_ref": item["inspection_ref"],
        "water_gauge": item["water"]["gauge"],
        "gauge_revision": item["water"]["gauge_revision"],
        "reading_sequence": item["water"]["reading_sequence"],
        "certificate": item["water"]["certificate"],
        "water_interval": [item["water"]["lower_mm"], item["water"]["upper_mm"]],
        "facility_reports": sorted(proof["report"] for proof in item["capabilities"]
                                   if not required or proof["capability"] in required),
    } for item in packet["candidates"]]


def issue(conn, body, role=None):
    packet = readback(conn, body)
    query = packet["query"]
    stamp_data = {"reach": query["reach"], "as_of": query["as_of"]}
    if not packet["candidates"]:
        return {**stamp_data, "state": "no_candidates", "readback": packet["ramp_readback"]}
    reference = "ROSTER-" + token_hex(10).upper()
    issued_epoch = clock(query, "as_of")
    deadline = min(issued_epoch + 30 * 60,
                   min(clock(item["water"], "fresh_until") for item in packet["candidates"]))
    snapshot = roster_snapshot(packet)
    conn.execute(
        "INSERT INTO visit_rosters VALUES(?,?,?,?,?,?,?)",
        (reference, query["reach"], query["boat_class"], issued_epoch, deadline,
         json.dumps(query, ensure_ascii=False, separators=(",", ":"), sort_keys=True),
         json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"), sort_keys=True)),
    )
    conn.executemany(
        "INSERT INTO roster_entries VALUES(?,?,?,?,?)",
        ((reference, item["ramp"], item["revision"], item["grade"], position)
         for position, item in enumerate(packet["candidates"])),
    )
    return {
        **stamp_data, "roster": reference, "state": "issued",
        "valid_until": stamp(deadline), "candidate_count": len(snapshot),
        "candidates": snapshot,
    }


def row_for(conn, key):
    row = conn.execute("SELECT * FROM visit_rosters WHERE roster=?", (key,)).fetchone()
    if not row:
        fail("Unknown visit candidate roster", "roster_missing", 404)
    return dict(row)


def certificate_replaced(conn, saved, as_of):
    """A newer gauge certificate invalidates the reading the roster was built on."""
    row = conn.execute(
        "SELECT revision FROM gauge_calibrations WHERE gauge=? AND valid_from<=? "
        "ORDER BY valid_from DESC LIMIT 1",
        (saved["water_gauge"], as_of),
    ).fetchone()
    return row is not None and row["revision"] != saved["gauge_revision"]


def rejection(conn, record, as_of):
    """Re-evaluate the frozen roster without overwriting it; report the first drift found."""
    if as_of < record["issued_at"]:
        return "before_issue"
    queued = conn.execute("SELECT reason FROM roster_review_queue WHERE roster=?",
                          (record["roster"],)).fetchone()
    if queued:
        return queued["reason"]
    if as_of >= record["valid_until"]:
        return "validity_elapsed"
    query = json.loads(record["query_body"])
    packet = readback(conn, {**query, "as_of": stamp(as_of)})
    by_ramp = {item["ramp"]: item for item in packet["candidates"]}
    saved = json.loads(record["roster_body"])
    for item in saved:
        if certificate_replaced(conn, item, as_of):
            return "water_certificate_replaced"
    if [item["ramp"] for item in saved] != [item["ramp"] for item in packet["candidates"]]:
        return "candidate_set_changed"
    for item in saved:
        current = by_ramp.get(item["ramp"])
        if current is None:
            return "candidate_no_longer_usable"
        water = current["water"]
        if (water["gauge"], water["gauge_revision"], water["reading_sequence"]) != (
            item["water_gauge"], item["gauge_revision"], item["reading_sequence"]
        ):
            return "source_evidence_changed"
        if current["revision"] != item["revision"] or current["grade"] != item["grade"]:
            return "ramp_profile_changed"
        # Only the capabilities the visit actually required can break the roster; sightings
        # for other facilities arriving later leave the issued sheet current.
        required = set(query["required"])
        current_reports = sorted(proof["report"] for proof in current["capabilities"]
                                 if not required or proof["capability"] in required)
        if current_reports != item["facility_reports"]:
            return "facility_evidence_changed"
    return None


def inspect(conn, body, role=None):
    key = code(body, "roster")
    as_of = clock(body, "as_of") if body.get("as_of") is not None else now()
    record = row_for(conn, key)
    summary = {"roster": key, "reach": record["reach"], "issued_at": stamp(record["issued_at"]),
               "valid_until": stamp(record["valid_until"]),
               "candidates": json.loads(record["roster_body"])}
    cause = rejection(conn, record, as_of)
    if cause:
        return {**summary, "state": "recheck_required", "reason": cause}
    return {**summary, "state": "current"}


def monitor(conn):
    """Move stale rosters onto the recheck queue; the stored roster itself is never rewritten."""
    at = now()
    rows = conn.execute(
        "SELECT r.* FROM visit_rosters r LEFT JOIN roster_review_queue q USING(roster) "
        "WHERE q.roster IS NULL AND r.issued_at<=? ORDER BY r.valid_until LIMIT 100", (at,),
    ).fetchall()
    for row in rows:
        reason = rejection(conn, dict(row), at)
        if reason:
            conn.execute("INSERT INTO roster_review_queue VALUES(?,?,?)", (row["roster"], at, reason))


def queue(conn, body, role=None):
    packet = [dict(row) for row in conn.execute(
        "SELECT * FROM roster_review_queue ORDER BY detected_at DESC,roster LIMIT 50",
    )]
    return {"review": [{**row, "detected_at": stamp(row["detected_at"])} for row in packet]}
