-- Run only with event writers and dependent readers paused.
-- The empty staging table must already have a verified AUTO_INCREMENT above the
-- current and allocated legacy IDs. Capture legacy sample hashes before this swap.
SET SESSION lock_wait_timeout = 3;

RENAME TABLE
    koval_crm.ai_task_flow_events TO koval_crm.ai_task_flow_events_archive,
    koval_crm.ai_task_flow_events_next TO koval_crm.ai_task_flow_events;

-- The archive and active table have disjoint event IDs.
CREATE SQL SECURITY INVOKER VIEW koval_crm.ai_task_flow_events_history AS
SELECT id, logged_at, event, dedupe_key, status, details_json
FROM koval_crm.ai_task_flow_events
UNION ALL
SELECT id, logged_at, event, dedupe_key, status, details_json
FROM koval_crm.ai_task_flow_events_archive;
