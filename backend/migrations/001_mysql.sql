CREATE TABLE IF NOT EXISTS activities (
    id VARCHAR(128) NOT NULL,
    info JSON NOT NULL,
    published JSON NOT NULL,
    rules VARCHAR(128) NOT NULL,
    PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;

CREATE TABLE IF NOT EXISTS audit_events (
    actor_id VARCHAR(128) NOT NULL,
    action VARCHAR(64) NOT NULL,
    target VARCHAR(128) NOT NULL,
    request_id VARCHAR(128) NOT NULL,
    created_at VARCHAR(32) NOT NULL,
    id VARCHAR(128) NOT NULL,
    activity_id VARCHAR(128) NOT NULL,
    payload JSON NOT NULL,
    PRIMARY KEY (id),
    INDEX ix_audit_events_request_id (request_id),
    INDEX ix_audit_scope (activity_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;

CREATE TABLE IF NOT EXISTS candidates (
    job_id VARCHAR(128) NOT NULL,
    base_plan_version_id VARCHAR(128) NOT NULL,
    to_venue_id VARCHAR(128) NOT NULL,
    status VARCHAR(24) NOT NULL,
    id VARCHAR(128) NOT NULL,
    activity_id VARCHAR(128) NOT NULL,
    payload JSON NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT uq_job_venue UNIQUE (job_id, to_venue_id),
    CONSTRAINT ck_candidate_status CHECK (status IN ('PENDING_REVIEW','APPROVED','REJECTED')),
    INDEX ix_candidates_scope (activity_id, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;

CREATE TABLE IF NOT EXISTS incidents (
    venue_id VARCHAR(128) NOT NULL,
    reported_by VARCHAR(128) NOT NULL,
    reported_at VARCHAR(32) NOT NULL,
    risk_severity VARCHAR(16) NOT NULL,
    id VARCHAR(128) NOT NULL,
    activity_id VARCHAR(128) NOT NULL,
    payload JSON NOT NULL,
    PRIMARY KEY (id),
    INDEX ix_incident_activity_time (activity_id, reported_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;

CREATE TABLE IF NOT EXISTS planning_jobs (
    incident_id VARCHAR(128) NOT NULL,
    base_plan_version_id VARCHAR(128) NOT NULL,
    status VARCHAR(32) NOT NULL,
    snapshot JSON NOT NULL,
    id VARCHAR(128) NOT NULL,
    activity_id VARCHAR(128) NOT NULL,
    payload JSON NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_job_status CHECK (status IN ('QUEUED','RUNNING','SUCCEEDED','FAILED','NO_FEASIBLE_SOLUTION')),
    INDEX ix_jobs_activity_incident (activity_id, incident_id),
    INDEX ix_planning_jobs_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;

CREATE TABLE IF NOT EXISTS planning_stage_runs (
    job_id VARCHAR(128) NOT NULL,
    stage VARCHAR(32) NOT NULL,
    status VARCHAR(16) NOT NULL,
    started_at VARCHAR(32) NOT NULL,
    finished_at VARCHAR(32) NOT NULL,
    id VARCHAR(128) NOT NULL,
    activity_id VARCHAR(128) NOT NULL,
    payload JSON NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT uq_job_stage UNIQUE (job_id, stage)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;

CREATE TABLE IF NOT EXISTS replays (
    `key` VARCHAR(128) NOT NULL,
    body JSON NOT NULL,
    result JSON NOT NULL,
    PRIMARY KEY (`key`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;

CREATE TABLE IF NOT EXISTS reservations (
    activity_id VARCHAR(128) NOT NULL,
    venue_id VARCHAR(128) NOT NULL,
    start_at VARCHAR(128) NOT NULL,
    end_at VARCHAR(128) NOT NULL,
    PRIMARY KEY (activity_id, venue_id, start_at),
    INDEX ix_venue_window (venue_id, start_at, end_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;

CREATE TABLE IF NOT EXISTS sessions (
    digest VARCHAR(128) NOT NULL,
    user_id VARCHAR(128) NOT NULL,
    expires INTEGER NOT NULL,
    PRIMARY KEY (digest),
    INDEX ix_sessions_expires (expires)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;

CREATE TABLE IF NOT EXISTS users (
    id VARCHAR(128) NOT NULL,
    `role` VARCHAR(128) NOT NULL,
    activities JSON NOT NULL,
    venues JSON NOT NULL,
    password_hash VARCHAR(192) NOT NULL,
    PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;

CREATE TABLE IF NOT EXISTS venues (
    id VARCHAR(128) NOT NULL,
    name VARCHAR(128) NOT NULL,
    capacity INTEGER NOT NULL,
    available BOOL NOT NULL,
    version INTEGER NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_capacity CHECK (capacity >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
