CREATE TABLE IF NOT EXISTS activity_drafts (
    id VARCHAR(128) NOT NULL,
    scope_id VARCHAR(128) NOT NULL,
    version INTEGER NOT NULL,
    data JSON NOT NULL,
    PRIMARY KEY (id),
    INDEX ix_activity_drafts_scope_id (scope_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;

CREATE TABLE IF NOT EXISTS staff_availability (
    activity_id VARCHAR(128) NOT NULL,
    staff_id VARCHAR(128) NOT NULL,
    version INTEGER NOT NULL,
    windows JSON NOT NULL,
    PRIMARY KEY (activity_id, staff_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;

CREATE TABLE IF NOT EXISTS activity_dependencies (
    activity_id VARCHAR(128) NOT NULL,
    predecessor_id VARCHAR(128) NOT NULL,
    PRIMARY KEY (activity_id, predecessor_id),
    INDEX ix_activity_dependencies_predecessor_id (predecessor_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;

CREATE TABLE IF NOT EXISTS venue_scopes (
    venue_id VARCHAR(128) NOT NULL,
    scope_id VARCHAR(128) NOT NULL,
    PRIMARY KEY (venue_id),
    INDEX ix_venue_scopes_scope_id (scope_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
