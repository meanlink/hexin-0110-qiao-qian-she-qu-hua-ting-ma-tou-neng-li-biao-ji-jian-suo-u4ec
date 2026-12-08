"""Publish versioned ramp corridors, accepted boats and closures."""
from domain.fields import BOATS,choice,choices,clock,code,fail,integer,stamp,text


def reach(conn,key):
    row = conn.execute("SELECT * FROM reaches WHERE reach=?",(key,)).fetchone()
    if not row:
        fail("Unknown paddling reach","reach_missing",404)
    return dict(row)


def register_reach(conn,body,role=None):
    key = code(body,"reach")
    label = text(body,"label",low=4)
    datum = code(body,"datum")
    steward = code(body,"coordinator")
    conn.execute("INSERT INTO reaches VALUES(?,?,?,?)",(key,label,datum,steward))
    return reach(conn,key)


def details(conn,key,*,as_of=None):
    filter_at = "AND v.effective_at<=?" if as_of is not None else ""
    args = (key,as_of) if as_of is not None else (key,)
    row = conn.execute(
        "SELECT h.*,v.revision,v.effective_at,v.state,v.minimum_mm,v.maximum_mm,v.primary_gauge,v.alternate_gauge,"
        "v.inspection_ref,v.notice,r.datum FROM ramps h JOIN ramp_revisions v USING(ramp) JOIN reaches r USING(reach) "
        f"WHERE h.ramp=? {filter_at} ORDER BY v.effective_at DESC LIMIT 1",args,
    ).fetchone()
    if not row:
        fail("Ramp has no registered profile at that time","ramp_missing",404)
    result = dict(row)
    result["boats"] = [boat[0] for boat in conn.execute(
        "SELECT boat_class FROM ramp_boats WHERE ramp=? AND revision=? ORDER BY boat_class",
        (key,result["revision"]),
    )]
    return result


def publishing_guard(conn,key,waterway,usable_at):
    if key is None:
        return
    source = conn.execute(
        "SELECT g.reach,v.status FROM gauges g JOIN gauge_calibrations v USING(gauge) "
        "WHERE g.gauge=? AND v.valid_from<=? ORDER BY v.valid_from DESC LIMIT 1",
        (key,usable_at),
    ).fetchone()
    if not source or source["reach"]!=waterway or source["status"]!="active":
        fail("Ramp must bind an active certified gauge from its own reach","foreign_gauge",409)


def revise(conn,body,role=None):
    key = code(body,"ramp")
    channel = code(body,"reach")
    label = text(body,"public_name",low=4)
    trail = code(body,"access_ref")
    version = integer(body,"expected_revision",0,1000000)
    start = clock(body,"effective_at")
    prior = details(conn,key) if version else None
    reach(conn,channel)
    if prior:
        if version!=prior["head_revision"] or start<=prior["effective_at"]:
            fail("Publication must use the current ramp revision and advance time","ramp_moved",409)
        if (channel,label,trail)!=(prior["reach"],prior["public_name"],prior["access_ref"]):
            fail("Ramp reach and trail access identity need a separate registration","ramp_identity",409)
    state = choice(body,"state",("open","restricted","closed"))
    lower,upper = (integer(body,key,-15000,30000) for key in ("minimum_mm","maximum_mm"))
    if lower>upper:
        fail("Ramp water window has inverted bounds","ramp_bounds",409)
    primary = code(body,"primary_gauge")
    alternate = code(body,"alternate_gauge") if body.get("alternate_gauge") is not None else None
    if alternate==primary:
        fail("Alternate water feed must identify an independent gauge","duplicate_gauge",409)
    if state!="closed":
        for source in (primary,alternate):
            publishing_guard(conn,source,channel,start)
    elif not prior or (primary,alternate)!=(prior["primary_gauge"],prior["alternate_gauge"]):
        fail("A closure revises an existing ramp without changing its gauge assignment","closure_gauges",409)
    boats = choices(body,"boats",BOATS)
    inspection = code(body,"inspection_ref")
    note = text(body,"notice",low=8)
    if prior:
        conn.execute("UPDATE ramps SET head_revision=? WHERE ramp=?",(version+1,key))
    else:
        conn.execute("INSERT INTO ramps VALUES(?,?,?,?,1)",(key,channel,label,trail))
    conn.execute(
        "INSERT INTO ramp_revisions VALUES(?,?,?,?,?,?,?,?,?,?)",
        (key,version+1,start,state,lower,upper,primary,alternate,inspection,note),
    )
    conn.executemany("INSERT INTO ramp_boats VALUES(?,?,?)",((key,version+1,boat) for boat in boats))
    return view(details(conn,key))


def view(row):
    return {**row,"effective_at":stamp(row["effective_at"])}


def read_ramp(conn,body,role=None):
    when = clock(body,"as_of") if body.get("as_of") is not None else None
    return view(details(conn,code(body,"ramp"),as_of=when))


def scope_at(conn,channel,as_of,boat,ramp=None):
    rows = conn.execute(
        "SELECT v.ramp FROM ramp_revisions v JOIN ramps h USING(ramp) JOIN ramp_boats b "
        "ON b.ramp=v.ramp AND b.revision=v.revision WHERE h.reach=? AND b.boat_class=? "
        "AND v.revision=(SELECT max(rv.revision) FROM ramp_revisions rv WHERE rv.ramp=v.ramp AND rv.effective_at<=?) "
        "AND (? IS NULL OR v.ramp=?) ORDER BY v.ramp LIMIT 501",
        (channel,boat,as_of,ramp,ramp),
    ).fetchall()
    if len(rows)>500:
        fail("Use a particular ramp when this reach exceeds 500 candidates","scope_limit",409)
    return [details(conn,row["ramp"],as_of=as_of) for row in rows]


def scope_reach(conn,channel,as_of):
    """Every ramp profile current in a reach at the given time, regardless of boat class."""
    rows = conn.execute(
        "SELECT v.ramp FROM ramp_revisions v JOIN ramps h USING(ramp) WHERE h.reach=? "
        "AND v.revision=(SELECT max(rv.revision) FROM ramp_revisions rv WHERE rv.ramp=v.ramp AND rv.effective_at<=?) "
        "ORDER BY v.ramp LIMIT 501",
        (channel,as_of),
    ).fetchall()
    if len(rows)>500:
        fail("Use a particular ramp when this reach exceeds 500 candidates","scope_limit",409)
    return [details(conn,row["ramp"],as_of=as_of) for row in rows]


def profile_history(conn,body,role=None):
    key = code(body,"ramp")
    at = clock(body,"as_of")
    active = details(conn,key,as_of=at)
    history = []
    for row in conn.execute(
        "SELECT revision,effective_at,state,inspection_ref,notice,minimum_mm,maximum_mm FROM ramp_revisions "
        "WHERE ramp=? ORDER BY revision DESC LIMIT 30",(key,),
    ):
        history.append({**view(dict(row)),"effective_in_view":row["revision"]==active["revision"],
                        "scheduled":row["effective_at"]>at})
    return {"ramp":key,"as_of":stamp(at),"current_revision":active["revision"],"history":history}


def close(conn,body,role=None):
    key = code(body,"ramp")
    expected = integer(body,"expected_revision",1,1000000)
    current = details(conn,key)
    if expected!=current["head_revision"] or current["state"]=="closed":
        fail("Closure requires the current open or restricted profile","closure_head",409)
    start = clock(body,"effective_at")
    reference = code(body,"inspection_ref")
    note = text(body,"reason",low=12)
    return revise(conn,{**current,"state":"closed","expected_revision":expected,"effective_at":stamp(start),
                        "inspection_ref":reference,"notice":note})
