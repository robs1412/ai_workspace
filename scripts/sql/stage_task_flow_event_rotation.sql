-- Create a fresh event table for a later cutover. This script moves no rows.
CREATE TABLE IF NOT EXISTS koval_crm.ai_task_flow_events_next
    LIKE koval_crm.ai_task_flow_events;
