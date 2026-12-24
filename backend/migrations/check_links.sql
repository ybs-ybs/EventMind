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
WHERE j.id IS NULL OR v.id IS NULL
UNION ALL
SELECT 'approvals', a.id FROM approvals a
LEFT JOIN candidates c ON c.id = a.candidate_id AND c.activity_id = a.activity_id
LEFT JOIN users u ON u.id = a.actor_id
WHERE c.id IS NULL OR u.id IS NULL
UNION ALL
SELECT 'publications', p.id FROM publications p
LEFT JOIN approvals a ON a.id = p.approval_id AND a.activity_id = p.activity_id
WHERE a.id IS NULL OR a.decision <> 'APPROVE'
UNION ALL
SELECT 'tasks', t.id FROM tasks t
LEFT JOIN publications p ON p.id = t.publication_id AND p.activity_id = t.activity_id
LEFT JOIN operation_entries e ON e.id = t.publication_id AND e.activity_id = t.activity_id
    AND e.kind = 'DISPATCH' AND e.target_id = t.id
LEFT JOIN users u ON u.id = t.staff_id
LEFT JOIN venues v ON v.id = t.venue_id
WHERE (p.id IS NULL AND e.id IS NULL) OR u.id IS NULL OR v.id IS NULL
   OR t.plan_version_id <> COALESCE(p.published->>'$.plan_version_id', e.details->>'$.plan_version_id')
UNION ALL
SELECT 'check_ins', s.id FROM check_ins s
LEFT JOIN activities a ON a.id = s.activity_id
LEFT JOIN users u ON u.id = s.participant_id
WHERE a.id IS NULL OR u.id IS NULL
UNION ALL
SELECT 'activity_drafts', d.id FROM activity_drafts d
LEFT JOIN activities a ON a.id = d.scope_id
LEFT JOIN venues v ON v.id = d.data->>'$.venue_id'
WHERE a.id IS NULL OR v.id IS NULL
UNION ALL
SELECT 'staff_availability', s.staff_id FROM staff_availability s
LEFT JOIN activities a ON a.id = s.activity_id
LEFT JOIN users u ON u.id = s.staff_id
WHERE a.id IS NULL OR u.id IS NULL OR u.role <> 'STAFF'
UNION ALL
SELECT 'activity_dependencies', d.activity_id FROM activity_dependencies d
LEFT JOIN activities a ON a.id = d.activity_id
LEFT JOIN activities p ON p.id = d.predecessor_id
WHERE a.id IS NULL OR p.id IS NULL OR p.info->>'$.end_at' > a.info->>'$.start_at'
UNION ALL
SELECT 'venue_scopes', s.venue_id FROM venue_scopes s
LEFT JOIN activities a ON a.id = s.scope_id
LEFT JOIN venues v ON v.id = s.venue_id
WHERE a.id IS NULL OR v.id IS NULL
UNION ALL
SELECT 'equipment', e.id FROM equipment e
LEFT JOIN activities a ON a.id = e.scope_id
LEFT JOIN venues v ON v.id = e.venue_id
WHERE a.id IS NULL OR (e.venue_id IS NOT NULL AND v.id IS NULL)
UNION ALL
SELECT 'resource_requirements', r.activity_id FROM resource_requirements r
LEFT JOIN activities a ON a.id = r.activity_id
WHERE a.id IS NULL
UNION ALL
SELECT 'equipment_bookings', b.equipment_id FROM equipment_bookings b
LEFT JOIN activities a ON a.id = b.activity_id
LEFT JOIN equipment e ON e.id = b.equipment_id
WHERE e.id IS NULL OR a.id IS NULL OR b.start_at >= b.end_at
   OR (b.released_at IS NULL AND a.published->>'$.plan_version_id' <> b.plan_version_id)
UNION ALL
SELECT 'equipment_overlap', b.equipment_id FROM equipment_bookings b
JOIN equipment_bookings x ON x.equipment_id = b.equipment_id AND b.plan_version_id < x.plan_version_id
WHERE b.released_at IS NULL AND x.released_at IS NULL
  AND b.start_at < x.end_at AND x.start_at < b.end_at;
