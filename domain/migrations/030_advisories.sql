CREATE TABLE visit_advisories(
    advisory TEXT PRIMARY KEY,
    ramp TEXT NOT NULL,
    ramp_revision INTEGER NOT NULL,
    gauge TEXT NOT NULL,
    gauge_revision INTEGER NOT NULL,
    reading_sequence INTEGER NOT NULL REFERENCES observed_water(sequence),
    inspected_at INTEGER NOT NULL,
    valid_until INTEGER NOT NULL,
    query_body TEXT NOT NULL,
    certificate_body TEXT NOT NULL,
    CHECK(inspected_at<valid_until),
    FOREIGN KEY(ramp,ramp_revision) REFERENCES ramp_revisions(ramp,revision),
    FOREIGN KEY(gauge,gauge_revision) REFERENCES gauge_calibrations(gauge,revision)
) WITHOUT ROWID;

CREATE TABLE advisory_withdrawals(
    advisory TEXT PRIMARY KEY REFERENCES visit_advisories(advisory),
    at INTEGER NOT NULL,
    notice TEXT NOT NULL
) WITHOUT ROWID;

CREATE TABLE visit_review_queue(
    advisory TEXT PRIMARY KEY REFERENCES visit_advisories(advisory),
    detected_at INTEGER NOT NULL,
    reason TEXT NOT NULL
) WITHOUT ROWID;
