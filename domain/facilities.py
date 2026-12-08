"""Separate witnessed submissions from approved capability postings."""
from domain import ramps
from domain.fields import CAPABILITIES,choice,clock,code,fail,integer,stamp,text


def find_report(conn,key):
    row = conn.execute("SELECT * FROM facility_reports WHERE report=?",(key,)).fetchone()
    if not row:
        fail("Unknown visit report","facility_report_missing",404)
    return dict(row)


def submit(conn,body,role=None):
    key = code(body,"report")
    ramp = code(body,"ramp")
    revision = integer(body,"ramp_revision",1,1000000)
    cap = choice(body,"capability",CAPABILITIES)
    finding = choice(body,"finding",("available","absent","blocked"))
    witness = code(body,"witness")
    evidence = text(body,"evidence",low=8)
    seen,entered,until = (clock(body,field) for field in ("witnessed_at","filed_at","valid_until"))
    if not seen<=entered<until or until-seen>30*86400:
        fail("Facility witness must follow the field clock and expire within thirty days","facility_clock",409)
    active = ramps.details(conn,ramp,as_of=seen)
    if revision!=active["revision"] or active["state"]=="closed":
        fail("Witness does not identify the ramp version seen in the field","report_ramp_revision",409)
    conn.execute("INSERT INTO facility_reports VALUES(?,?,?,?,?,?,?,?,?,?)",
                 (key,ramp,revision,cap,finding,seen,entered,until,witness,evidence))
    return {"report":key,"capability":cap,"ramp_revision":revision,"state":"pending_review"}


def approved(conn,key):
    row = conn.execute("SELECT * FROM facility_postings WHERE report=?",(key,)).fetchone()
    return dict(row) if row else None


def approve(conn,body,role=None):
    key = code(body,"report")
    check_at = clock(body,"approved_at")
    reference = code(body,"approval_ref")
    first = find_report(conn,key)
    active = ramps.details(conn,first["ramp"],as_of=check_at)
    if active["revision"]!=first["ramp_revision"] or active["state"]=="closed":
        fail("Ramp was revised before the observation could be certified","report_superseded",409)
    if not first["filed_at"]<=check_at<first["valid_until"]:
        fail("Report must be on file and still current at approval","facility_review_window",409)
    before = approved(conn,key)
    if before:
        if (before["approved_at"],before["approval_ref"])!=(check_at,reference):
            fail("Use a new witnessed visit for an altered approval","report_already_approved",409)
        return posting_view(before)
    last = conn.execute(
        "SELECT max(witnessed_at),max(approved_at) FROM facility_postings "
        "WHERE ramp=? AND ramp_revision=? AND capability=?",(first["ramp"],first["ramp_revision"],first["capability"]),
    ).fetchone()
    if last[0] is not None and (first["witnessed_at"]<=last[0] or check_at<last[1]):
        fail("A newer witnessed facility decision is already approved","older_observation",409)
    fields = ("report","ramp","ramp_revision","capability","finding","witnessed_at")
    conn.execute("INSERT INTO facility_postings VALUES(?,?,?,?,?,?,?,?,?)",
                 (*tuple(first[field] for field in fields),check_at,first["valid_until"],reference))
    return posting_view(approved(conn,key))


def posting_view(row):
    return {**row,**{key:stamp(row[key]) for key in ("witnessed_at","approved_at","valid_until")}}


LATEST_PREDICATE = (
    "NOT EXISTS(SELECT 1 FROM facility_postings n WHERE n.ramp=p.ramp AND n.ramp_revision=p.ramp_revision "
    "AND n.capability=p.capability AND n.approved_at<=? AND n.witnessed_at>p.witnessed_at)"
)


def hard_matches(conn,requested,as_of):
    if not requested:
        return None
    slots = ",".join("?" for _ in requested)
    rows = conn.execute(
        "SELECT p.ramp,p.ramp_revision FROM facility_postings p "
        f"WHERE p.capability IN ({slots}) AND p.finding='available' AND p.approved_at<=? AND p.valid_until>? "
        f"AND {LATEST_PREDICATE} GROUP BY p.ramp,p.ramp_revision HAVING count(DISTINCT p.capability)=?",
        (*requested,as_of,as_of,as_of,len(requested)),
    )
    return {(row["ramp"],row["ramp_revision"]) for row in rows}


def verified(conn,ramp,revision,as_of):
    rows = conn.execute(
        "SELECT p.*,f.witness,f.evidence FROM facility_postings p JOIN facility_reports f USING(report) "
        f"WHERE p.ramp=? AND p.ramp_revision=? AND p.approved_at<=? AND {LATEST_PREDICATE} ORDER BY p.capability",
        (ramp,revision,as_of,as_of),
    )
    return {row["capability"]:{**posting_view(dict(row)),
             "state":row["finding"] if row["valid_until"]>as_of else "witness_expired"}
            for row in rows}


def read_facilities(conn,body,role=None):
    key = code(body,"ramp")
    as_of = clock(body,"as_of")
    this = ramps.details(conn,key,as_of=as_of)
    return {"ramp":key,"revision":this["revision"],"as_of":stamp(as_of),
            "capabilities":verified(conn,key,this["revision"],as_of)}


def pending(conn,body,role=None):
    target = code(body,"ramp")
    return {"ramp":target,"pending":pending_witnesses(conn,target)}


def pending_witnesses(conn,ramp,revision=None):
    """Witnessed reports still awaiting steward review; they never certify a capability."""
    if revision is None:
        rows = conn.execute(
            "SELECT f.* FROM facility_reports f LEFT JOIN facility_postings p USING(report) "
            "WHERE f.ramp=? AND p.report IS NULL ORDER BY f.witnessed_at DESC, f.report LIMIT 30",(ramp,),
        )
    else:
        rows = conn.execute(
            "SELECT f.* FROM facility_reports f LEFT JOIN facility_postings p USING(report) "
            "WHERE f.ramp=? AND f.ramp_revision=? AND p.report IS NULL "
            "ORDER BY f.witnessed_at DESC, f.report LIMIT 30",(ramp,revision),
        )
    return [{**dict(row),"witnessed_at":stamp(row["witnessed_at"]),
             "filed_at":stamp(row["filed_at"]),"valid_until":stamp(row["valid_until"])}
            for row in rows]


def ledger(conn,ramp,revision,as_of):
    """Every certified posting for a ramp version, marking the single ruling per capability.

    Only the latest witnessed posting per capability can rule a decision. Older approved
    postings stay visible as superseded evidence and an expired ruling is flagged rather
    than dropped, so a desk officer can see which record the search trusts and why.
    """
    rows = conn.execute(
        "SELECT p.*,f.witness,f.evidence FROM facility_postings p JOIN facility_reports f USING(report) "
        "WHERE p.ramp=? AND p.ramp_revision=? AND p.approved_at<=? ORDER BY p.capability,p.witnessed_at DESC,p.approved_at DESC",
        (ramp,revision,as_of),
    ).fetchall()
    latest_seen = set()
    items = []
    for row in rows:
        entry = posting_view(dict(row))
        is_latest = row["capability"] not in latest_seen
        latest_seen.add(row["capability"])
        if not is_latest:
            entry["state"] = "superseded"
        elif row["valid_until"]<=as_of:
            entry["state"] = "witness_expired"
        else:
            entry["state"] = row["finding"]
        entry["ruling"] = is_latest
        items.append(entry)
    return items


def missing_capabilities(ledger_items,required):
    """Required capabilities with no current ruling that the facility is available."""
    current = {item["capability"]:item["state"] for item in ledger_items if item["ruling"]}
    return sorted(cap for cap in required if current.get(cap)!="available")
