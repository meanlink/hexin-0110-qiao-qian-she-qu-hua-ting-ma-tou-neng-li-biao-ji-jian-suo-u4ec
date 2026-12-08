CREATE TABLE reaches(
    reach TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    datum TEXT NOT NULL,
    coordinator TEXT NOT NULL
) WITHOUT ROWID;

CREATE TABLE ramps(
    ramp TEXT PRIMARY KEY,
    reach TEXT NOT NULL REFERENCES reaches(reach),
    public_name TEXT NOT NULL,
    access_ref TEXT NOT NULL,
    head_revision INTEGER NOT NULL CHECK(head_revision>0)
) WITHOUT ROWID;

CREATE TABLE ramp_revisions(
    ramp TEXT NOT NULL REFERENCES ramps(ramp),
    revision INTEGER NOT NULL CHECK(revision>0),
    effective_at INTEGER NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('open','restricted','closed')),
    minimum_mm INTEGER NOT NULL,
    maximum_mm INTEGER NOT NULL,
    primary_gauge TEXT NOT NULL REFERENCES gauges(gauge),
    alternate_gauge TEXT REFERENCES gauges(gauge),
    inspection_ref TEXT NOT NULL,
    notice TEXT NOT NULL,
    PRIMARY KEY(ramp,revision),
    UNIQUE(ramp,effective_at),
    CHECK(minimum_mm<=maximum_mm AND (alternate_gauge IS NULL OR alternate_gauge<>primary_gauge))
) WITHOUT ROWID;

CREATE TABLE ramp_boats(
    ramp TEXT NOT NULL,
    revision INTEGER NOT NULL,
    boat_class TEXT NOT NULL CHECK(boat_class IN ('kayak','canoe','dinghy')),
    PRIMARY KEY(ramp,revision,boat_class),
    FOREIGN KEY(ramp,revision) REFERENCES ramp_revisions(ramp,revision)
) WITHOUT ROWID;

CREATE INDEX ramp_reach_lookup ON ramps(reach);
CREATE INDEX ramp_as_of_lookup ON ramp_revisions(ramp,effective_at DESC);
