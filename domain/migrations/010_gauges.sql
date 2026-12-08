CREATE TABLE gauges(
    gauge TEXT PRIMARY KEY,
    reach TEXT NOT NULL REFERENCES reaches(reach),
    input_datum TEXT NOT NULL,
    label TEXT NOT NULL,
    head_revision INTEGER NOT NULL CHECK(head_revision>0)
) WITHOUT ROWID;

CREATE TABLE gauge_calibrations(
    gauge TEXT NOT NULL REFERENCES gauges(gauge),
    revision INTEGER NOT NULL CHECK(revision>0),
    valid_from INTEGER NOT NULL,
    offset_mm INTEGER NOT NULL,
    tolerance_mm INTEGER NOT NULL CHECK(tolerance_mm BETWEEN 0 AND 500),
    freshness_s INTEGER NOT NULL CHECK(freshness_s BETWEEN 60 AND 14400),
    status TEXT NOT NULL CHECK(status IN ('active','withdrawn')),
    certificate TEXT NOT NULL,
    PRIMARY KEY(gauge,revision),
    UNIQUE(gauge,valid_from)
) WITHOUT ROWID;

CREATE TABLE observed_water(
    sequence INTEGER PRIMARY KEY,
    observation TEXT NOT NULL,
    edition INTEGER NOT NULL CHECK(edition>0),
    gauge TEXT NOT NULL,
    gauge_revision INTEGER NOT NULL,
    measured_at INTEGER NOT NULL,
    recorded_at INTEGER NOT NULL,
    reported_mm INTEGER NOT NULL,
    quality TEXT NOT NULL CHECK(quality IN ('usable','alert')),
    source_ref TEXT NOT NULL,
    UNIQUE(observation,edition),
    FOREIGN KEY(gauge,gauge_revision) REFERENCES gauge_calibrations(gauge,revision),
    CHECK(measured_at<=recorded_at)
);

CREATE INDEX water_recent_measurement ON observed_water(gauge,measured_at DESC,recorded_at DESC,sequence DESC);
