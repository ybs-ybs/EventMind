-- Read-only. Empty result means no broken references among the joins below.
SELECT 'sessions' AS source_table, LEFT(s.digest, 12) AS row_id
FROM sessions s LEFT JOIN users u ON u.id = s.user_id
WHERE u.id IS NULL
UNION ALL
SELECT 'reservations', CONCAT_WS('/', r.activity_id, r.venue_id, r.start_at)
FROM reservations r
LEFT JOIN activities a ON a.id = r.activity_id
LEFT JOIN venues v ON v.id = r.venue_id
WHERE a.id IS NULL OR v.id IS NULL
UNION ALL
SELECT 'incidents', i.id FROM incidents i
LEFT JOIN activities a ON a.id = i.activity_id
LEFT JOIN venues v ON v.id = i.venue_id
LEFT JOIN users u ON u.id = i.reported_by
WHERE a.id IS NULL OR v.id IS NULL OR u.id IS NULL
UNION ALL
SELECT 'planning_jobs', j.id FROM planning_jobs j
LEFT JOIN incidents i ON i.id = j.incident_id AND i.activity_id = j.activity_id
WHERE i.id IS NULL
UNION ALL
SELECT 'planning_stage_runs', s.id FROM planning_stage_runs s
LEFT JOIN planning_jobs j ON j.id = s.job_id AND j.activity_id = s.activity_id
WHERE j.id IS NULL
UNION ALL
SELECT 'candidates', c.id FROM candidates c
LEFT JOIN planning_jobs j ON j.id = c.job_id AND j.activity_id = c.activity_id
    AND j.base_plan_version_id = c.base_plan_version_id
LEFT JOIN venues v ON v.id = c.to_venue_id
WHERE j.id IS NULL OR v.id IS NULL;
