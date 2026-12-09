# Task Flow event storage

Event history captures material changes and evidence. Task Flow packets hold the current task state. A poll that finds the same working route or protects a closed packet produces no new bridge event. The main recorder suppresses byte-for-byte retries of its latest unchanged event. Each scheduled reminder keeps its own occurrence.

## Staging and switching tables

Run [the staging SQL](../scripts/sql/stage_task_flow_event_rotation.sql) to create an empty `ai_task_flow_events_next` with the current schema and indexes. Check the new table has zero rows and the live table remains healthy. Current writers still use `ai_task_flow_events`.

Deploy the compatible readers before switching. Task Flow reporting, Workspaceboard decision dispatch and synchronization, AI Health reply evidence, and the older notice reader use the combined history view when it exists. They use the active table alone before the switch. Keep event-ID checkpoints and decision receipts intact across the switch. Verify the service accounts can read the archive and the history view before resuming work.

During an approved window, pause the affected event writers and readers. Verify the latest backup can restore the events table. Capture the current maximum event ID and representative payload hashes. Confirm that the archive name is available and the staging table is still empty. Set the staging auto-increment value above both the highest stored event ID and the legacy table’s next allocated ID. Run [the switch SQL](../scripts/sql/switch_task_flow_events.sql), which performs an atomic rename and creates the history view. Keep services paused through both statements. Verify archive hashes, ID ordering, test writes, and current task and decision readback before resuming jobs.

If checks fail after the rename and before writing resumes, remove the history view if it was created and reverse the rename with jobs paused. If the fresh table has received live events, preserve and reconcile those events before any reverse swap. An archived tablespace still occupies disk. Reclaiming its allocation is a separate maintenance operation.

## December 9 production rotation

The live table starts at ID 3,786,874. The archive contains 2,786,860 rows through ID 2,786,875. The existing reader name `ai_task_flow_events_history` spans both tables. Production used an empty archive placeholder so the view could be installed ahead of time, then replaced the placeholder, archive and active tables in one atomic rename. The placeholder moved to `ai_task_flow_events_empty_20261209`. The staging and switch scripts describe an initial setup. Running them again on this deployment would create another staging table or encounter the existing archive.

MariaDB 10.6 can materialize the full union when it receives a native prepared parameter for a history key. In production, EXPLAIN on one such lookup estimated a full scan of both branches. The same lookup with the connection's safely quoted parameter pushed the predicate into each branch and used `idx_dedupe_key`. Use the Workspaceboard history statement helper for those reads. For joins against history, apply the event predicate to both sides of the join.

AI Health keeps eight daily metadata snapshots on disk. It flags a table that grows by 128 MiB between samples or 256 MiB over the sampled window. These are estimated data and index sizes. Physical file allocation and disk returned after maintenance require filesystem or privileged tablespace readback.

## Archived evidence pilot

The first 160 archived event payloads have verified references in `koval_crm.ai_task_flow_event_payload_refs`. The local object is under the private Task Flow evidence directory. The independent copy is in the office AI backup server's `backups/task-flow-evidence` directory, together with the recovery manifest. The object filename is its compressed SHA-256 followed by `.gz`. The manifest filename is its SHA-256 followed by `.manifest.json`.

For a restore, look up the event ID in the reference table. Retrieve the named object using the approved backup service account and verify the compressed file's SHA-256 against `object_sha256`. Decompress it and extract exactly `byte_length` bytes starting at the zero-based `byte_offset`. Verify that slice against `payload_sha256` before decoding the JSON. The separately backed-up manifest lists the same event IDs, offsets, lengths and hashes if the reference table needs reconstruction.

The December 9 pilot recovered all 220,999 source bytes from a 15,990-byte object. The object SHA-256 is `e9af14ea4d6eb05b8ee4e13ec9be793ed2f0a24e0e5cbda5443d3f4f66343edf`. The manifest SHA-256 is `0258c8af41a30f5567df6c549e8a397184f9ee29387ceafd855923922d1e3329`. Both files were downloaded again for verification. The original archive remains the application read source. Broader migration requires reader integration, access and recovery verification, and measurements on representative newer evidence.
