"""Normalize independently certified water observations to a reach datum."""
from domain.fields import choice,clock,code,fail,integer,stamp,text
from domain.ramps import reach


def gauge(conn,key):
    row = conn.execute("SELECT * FROM gauges WHERE gauge=?",(key,)).fetchone()
    if not row:
        fail("Unknown water gauge","gauge_missing",404)
    return dict(row)


def calibration(conn,key,as_of=None):
    when = "" if as_of is None else "AND v.valid_from<=?"
    args = (key,) if as_of is None else (key,as_of)
    row = conn.execute(
        "SELECT g.*,v.revision,v.valid_from,v.offset_mm,v.tolerance_mm,v.freshness_s,v.status,v.certificate,r.datum "
        "FROM gauges g JOIN gauge_calibrations v USING(gauge) JOIN reaches r USING(reach) "
        f"WHERE g.gauge=? {when} ORDER BY v.valid_from DESC LIMIT 1",args,
    ).fetchone()
    return dict(row) if row else None


def certify(conn,body,role=None):
    key = code(body,"gauge")
    place = code(body,"reach")
    datum = code(body,"input_datum")
    label = text(body,"label",low=4)
    version = integer(body,"expected_revision",0,1000000)
    starts = clock(body,"valid_from")
    offset = integer(body,"offset_mm",-20000,20000)
    tolerance = integer(body,"tolerance_mm",0,500)
    freshness = integer(body,"freshness_s",60,14400)
    status = choice(body,"status",("active","withdrawn"))
    reference = code(body,"certificate")
    basis = reach(conn,place)
    if datum==basis["datum"] and offset:
        fail("An identical datum cannot carry an offset","equal_datum_offset",409)
    if version:
        current = gauge(conn,key)
        if current["head_revision"]!=version:
            fail("Calibration base revision has changed","calibration_moved",409)
        if (place,datum,label)!=(current["reach"],current["input_datum"],current["label"]):
            fail("A moved sensor or changed raw datum needs a new gauge","gauge_identity",409)
        prior = calibration(conn,key)
        recorded = conn.execute("SELECT max(recorded_at) FROM observed_water WHERE gauge=?",(key,)).fetchone()[0]
        if starts<=prior["valid_from"] or (recorded is not None and starts<=recorded):
            fail("Correction must follow the prior calibration and its recorded observations","calibration_backdate",409)
        conn.execute("UPDATE gauges SET head_revision=? WHERE gauge=?",(version+1,key))
    else:
        if status=="withdrawn":
            fail("First gauge calibration must be active","gauge_initial_state",409)
        conn.execute("INSERT INTO gauges VALUES(?,?,?,?,1)",(key,place,datum,label))
    conn.execute("INSERT INTO gauge_calibrations VALUES(?,?,?,?,?,?,?,?)",
                 (key,version+1,starts,offset,tolerance,freshness,status,reference))
    return show_calibration(calibration(conn,key))


def show_calibration(item):
    return {**item,"valid_from":stamp(item["valid_from"])}


def read_calibration(conn,body,role=None):
    key = code(body,"gauge")
    moment = clock(body,"as_of") if body.get("as_of") is not None else None
    profile = calibration(conn,key,moment)
    if profile is None:
        fail("Gauge no longer has a visible calibrated version","calibration_missing",404)
    return show_calibration(profile)


def latest_edition(conn,key):
    row = conn.execute("SELECT * FROM observed_water WHERE observation=? ORDER BY edition DESC LIMIT 1",(key,)).fetchone()
    return dict(row) if row else None


def record_level(conn,body,role=None):
    key = code(body,"observation")
    source = code(body,"gauge")
    datum = code(body,"input_datum")
    expected = integer(body,"expected_edition",0,1000000)
    revision = integer(body,"gauge_revision",1,1000000)
    observed,recorded = (clock(body,key) for key in ("measured_at","recorded_at"))
    reported = integer(body,"reported_mm",-30000,30000)
    quality = choice(body,"quality",("usable","alert"))
    reference = code(body,"source_ref")
    if observed>recorded:
        fail("Gauge cannot report an observation before measuring","reading_clock",409)
    calibrated = calibration(conn,source,recorded)
    if not calibrated or calibrated["status"]!="active" or calibrated["revision"]!=revision:
        fail("Reading needs the gauge calibration effective when recorded","reading_calibration",409)
    if datum!=calibrated["input_datum"]:
        fail("Reading uses a datum different from the source certificate","reading_datum",409)
    prior = latest_edition(conn,key)
    if expected!=(prior["edition"] if prior else 0):
        fail("Another correction already used this observation edition","reading_edition",409)
    if prior and ((source,observed)!=(prior["gauge"],prior["measured_at"]) or recorded<=prior["recorded_at"]):
        fail("Correction retains original measurement identity and advances the report clock","reading_identity",409)
    conn.execute(
        "INSERT INTO observed_water(observation,edition,gauge,gauge_revision,measured_at,recorded_at,reported_mm,"
        "quality,source_ref) VALUES(?,?,?,?,?,?,?,?,?)",
        (key,expected+1,source,revision,observed,recorded,reported,quality,reference),
    )
    return latest_edition(conn,key)


def water_proof(conn,key,channel,as_of):
    profile = calibration(conn,key,as_of)
    metadata = {"gauge":key}
    if profile is None:
        return {**metadata,"state":"calibration_missing"}
    metadata.update({"gauge_revision":profile["revision"],"datum":profile["datum"],"certificate":profile["certificate"]})
    if profile["reach"]!=channel:
        return {**metadata,"state":"gauge_wrong_reach"}
    if profile["status"]!="active":
        return {**metadata,"state":"gauge_withdrawn"}
    observed = conn.execute(
        "SELECT * FROM observed_water WHERE gauge=? AND measured_at<=? AND recorded_at<=? "
        "ORDER BY measured_at DESC,recorded_at DESC,sequence DESC LIMIT 1",(key,as_of,as_of),
    ).fetchone()
    if observed is None:
        return {**metadata,"state":"no_reading"}
    metadata.update({"observation":observed["observation"],"reading_edition":observed["edition"],
                     "reading_sequence":observed["sequence"],"source_ref":observed["source_ref"],
                     "measured_at":stamp(observed["measured_at"]),"recorded_at":stamp(observed["recorded_at"])})
    if observed["gauge_revision"]!=profile["revision"]:
        return {**metadata,"state":"calibration_replaced"}
    if observed["quality"]!="usable":
        return {**metadata,"state":"reading_alert"}
    expires = observed["measured_at"]+profile["freshness_s"]
    if expires<=as_of:
        return {**metadata,"state":"stale_reading","fresh_until":stamp(expires)}
    level = observed["reported_mm"]+profile["offset_mm"]
    error = profile["tolerance_mm"]
    return {**metadata,"state":"usable","reported_mm":observed["reported_mm"],"offset_mm":profile["offset_mm"],
            "level_mm":level,"lower_mm":level-error,"upper_mm":level+error,"fresh_until":stamp(expires)}


def inspect_level(conn,body,role=None):
    channel = code(body,"reach")
    reach(conn,channel)
    return water_proof(conn,code(body,"gauge"),channel,clock(body,"as_of"))


def observation_history(conn,body,role=None):
    key = code(body,"observation")
    at = clock(body,"as_of")
    publication = latest_edition(conn,key)
    if not publication:
        fail("Unknown source observation","observation_missing",404)
    current = calibration(conn,publication["gauge"],at)
    editions = []
    for row in conn.execute(
        "SELECT * FROM observed_water WHERE observation=? AND recorded_at<=? ORDER BY edition DESC LIMIT 20",(key,at),
    ):
        version = dict(row)
        editions.append({
            **version,"measured_at":stamp(version["measured_at"]),"recorded_at":stamp(version["recorded_at"]),
            "matches_calibration":bool(current and current["status"]=="active" and current["revision"]==version["gauge_revision"]),
        })
    return {"observation":key,"as_of":stamp(at),"visible_editions":editions}


def edition_proof(conn,key,edition):
    row = conn.execute(
        "SELECT o.*,g.input_datum,c.offset_mm,c.tolerance_mm,c.certificate,r.datum "
        "FROM observed_water o JOIN gauge_calibrations c ON c.gauge=o.gauge AND c.revision=o.gauge_revision "
        "JOIN gauges g ON g.gauge=o.gauge JOIN reaches r USING(reach) WHERE o.observation=? AND o.edition=?",
        (key,edition),
    ).fetchone()
    if not row:
        fail("Observation edition does not exist","observation_edition_missing",404)
    normalized = row["reported_mm"]+row["offset_mm"]
    tolerance = row["tolerance_mm"]
    return {
        "edition":edition,"gauge_revision":row["gauge_revision"],"certificate":row["certificate"],
        "raw_mm":row["reported_mm"],"input_datum":row["input_datum"],"canonical_datum":row["datum"],
        "offset_mm":row["offset_mm"],"canonical_mm":normalized,"water_band_mm":[normalized-tolerance,normalized+tolerance],
        "source_ref":row["source_ref"],"recorded_at":stamp(row["recorded_at"]),
    }


def compare_editions(conn,body,role=None):
    key = code(body,"observation")
    before = integer(body,"before",1,1000000)
    after = integer(body,"after",before+1,1000000)
    previous,current = (edition_proof(conn,key,edition) for edition in (before,after))
    return {"observation":key,"before":previous,"after":current,
            "raw_delta_mm":current["raw_mm"]-previous["raw_mm"],
            "calibration_delta_mm":current["offset_mm"]-previous["offset_mm"],
            "canonical_delta_mm":current["canonical_mm"]-previous["canonical_mm"]}
