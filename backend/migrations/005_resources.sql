-- 004 后执行。设备逐台编号，审批保留各计划版本的占用历史。
CREATE TABLE IF NOT EXISTS equipment (
    id VARCHAR(128) PRIMARY KEY,
    scope_id VARCHAR(128) NOT NULL,
    name VARCHAR(100) NOT NULL,
    kind VARCHAR(64) NOT NULL,
    venue_id VARCHAR(128),
    available BOOLEAN NOT NULL,
    version INT NOT NULL,
    effective_at VARCHAR(32) NOT NULL,
    INDEX ix_equipment_scope_id (scope_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;

CREATE TABLE IF NOT EXISTS resource_requirements (
    activity_id VARCHAR(128) PRIMARY KEY,
    version INT NOT NULL,
    staff_count INT NOT NULL,
    equipment JSON NOT NULL,
    effective_at VARCHAR(32) NOT NULL,
    CONSTRAINT ck_staff_count CHECK (staff_count > 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;

CREATE TABLE IF NOT EXISTS equipment_bookings (
    equipment_id VARCHAR(128) NOT NULL,
    plan_version_id VARCHAR(128) NOT NULL,
    activity_id VARCHAR(128) NOT NULL,
    start_at VARCHAR(32) NOT NULL,
    end_at VARCHAR(32) NOT NULL,
    released_at VARCHAR(32),
    PRIMARY KEY (equipment_id, plan_version_id),
    INDEX ix_equipment_bookings_activity_id (activity_id),
    INDEX ix_equipment_window (equipment_id, released_at, start_at, end_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_bin;
