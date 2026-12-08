CREATE TABLE visit_rosters(
    roster TEXT PRIMARY KEY,
    reach TEXT NOT NULL REFERENCES reaches(reach),
    boat_class TEXT NOT NULL CHECK(boat_class IN ('kayak','canoe','dinghy')),
    issued_at INTEGER NOT NULL,
    valid_until INTEGER NOT NULL,
    query_body TEXT NOT NULL,
    roster_body TEXT NOT NULL,
    CHECK(issued_at<valid_until)
) WITHOUT ROWID;

CREATE TABLE roster_entries(
    roster TEXT NOT NULL REFERENCES visit_rosters(roster),
    ramp TEXT NOT NULL,
    ramp_revision INTEGER NOT NULL,
    grade TEXT NOT NULL CHECK(grade IN ('verified','conditional')),
    position INTEGER NOT NULL CHECK(position>=0),
    PRIMARY KEY(roster,ramp),
    FOREIGN KEY(ramp,ramp_revision) REFERENCES ramp_revisions(ramp,revision)
) WITHOUT ROWID;

CREATE TABLE roster_review_queue(
    roster TEXT PRIMARY KEY REFERENCES visit_rosters(roster),
    detected_at INTEGER NOT NULL,
    reason TEXT NOT NULL
) WITHOUT ROWID;
