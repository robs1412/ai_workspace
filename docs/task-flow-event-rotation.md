# Task Flow event storage

Event history captures material changes and evidence. Task Flow packets hold the current task state. A poll that finds the same working route or protects a closed packet produces no new bridge event. The main recorder suppresses byte-for-byte retries of its latest unchanged event. Each scheduled reminder keeps its own occurrence.

## Staging and switching tables

Run [the staging SQL](../scripts/sql/stage_task_flow_event_rotation.sql) to create an empty `ai_task_flow_events_next` with the current schema and indexes. Check the new table has zero rows and the live table remains healthy. Current writers still use `ai_task_flow_events`.

Deploy the compatible readers before switching. Task Flow reporting, Workspaceboard decision dispatch and synchronization, AI Health reply evidence, and the older notice reader use the combined history view when it exists. They use the active table alone before the switch. Keep event-ID checkpoints and decision receipts intact across the switch. Verify the service accounts can read the archive and the history view before resuming work.

During an approved window, pause the affected event writers and readers. Verify the latest backup can restore the events table. Capture the current maximum event ID and representative payload hashes. Confirm that the archive name is available and the staging table is still empty. Set the staging auto-increment value above both the highest stored event ID and the legacy table’s next allocated ID. Run [the switch SQL](../scripts/sql/switch_task_flow_events.sql), which performs an atomic rename and creates the history view. Keep services paused through both statements. Verify archive hashes, ID ordering, test writes, and current task and decision readback before resuming jobs.

If checks fail after the rename and before writing resumes, remove the history view if it was created and reverse the rename with jobs paused. If the fresh table has received live events, preserve and reconcile those events before any reverse swap. An archived tablespace still occupies disk. Reclaiming its allocation is a separate maintenance operation.
