CREATE TABLE facility_reports(
    report TEXT PRIMARY KEY,
    ramp TEXT NOT NULL,
    ramp_revision INTEGER NOT NULL,
    capability TEXT NOT NULL CHECK(capability IN ('handrail','parking','low-step','public-access','dolly-path')),
    finding TEXT NOT NULL CHECK(finding IN ('available','absent','blocked')),
    witnessed_at INTEGER NOT NULL,
    filed_at INTEGER NOT NULL,
    valid_until INTEGER NOT NULL,
    witness TEXT NOT NULL,
    evidence TEXT NOT NULL,
    FOREIGN KEY(ramp,ramp_revision) REFERENCES ramp_revisions(ramp,revision),
    CHECK(witnessed_at<=filed_at AND filed_at<valid_until)
) WITHOUT ROWID;

CREATE TABLE facility_postings(
    report TEXT PRIMARY KEY REFERENCES facility_reports(report),
    ramp TEXT NOT NULL,
    ramp_revision INTEGER NOT NULL,
    capability TEXT NOT NULL,
    finding TEXT NOT NULL,
    witnessed_at INTEGER NOT NULL,
    approved_at INTEGER NOT NULL,
    valid_until INTEGER NOT NULL,
    approval_ref TEXT NOT NULL,
    FOREIGN KEY(ramp,ramp_revision) REFERENCES ramp_revisions(ramp,revision),
    CHECK(witnessed_at<=approved_at AND approved_at<valid_until)
) WITHOUT ROWID;

CREATE INDEX inverted_facility
    ON facility_postings(capability,finding,approved_at,ramp,ramp_revision);
CREATE INDEX latest_facility
    ON facility_postings(ramp,ramp_revision,capability,witnessed_at DESC,approved_at DESC);
