# Task Flow database maintenance

The December 7 restart was followed by overlapping packet reads reported at three to seven minutes. The live Naomi checker plan scans about 9,641 packet rows because it combines a key prefix with a persona substring. The file sizes reported for Task Flow and email history exceed the sampled InnoDB data and index sizes. Physical allocation and the amount a rebuild will release still need an administrator's readback.

## Work sequence

1. Verify server version, current workload, data and temporary volume headroom, index and table definitions, and physical allocation for both event tables. Separate confirmed sizes from estimates. Confirm the latest backup and a usable restore path with the database administrator.
2. Rehearse an InnoDB rebuild on MariaDB 10.6 with a deliberately oversized synthetic file. Record logical row and index checks, physical bytes before and after, and a metadata-lock failure test. A production-size restored copy is the source for duration, temporary disk and I/O budgets.
3. Rehearse a bounded Naomi query against the existing result set. Preserve the prefix and legacy persona substring match. Scope the timeout to the Naomi status lookup and keep the intake poll's existing failure handling. Test an index ordered by update time locally before considering any live schema change. Record separately what that plan can and cannot fix.
4. After approval for production maintenance, capture allocation and baseline health, decide from verified reclaimable space, and rebuild one event table at a time with explicit online DDL and a short metadata-lock wait. Start with the smaller history table. Require successful readback and a return to baseline before proceeding to the Task Flow event table.
5. Verify physical bytes released, filesystem availability, schema and index parity, readability of representative audit records, and normal writer and report behavior. Compare app latency and database waits with baseline. Review growth and retention with owners before proposing historical deletion.

## Production readiness

The administrator needs read access to file allocation and backup status. The rehearsal must establish a defensible disk and I/O budget for the window. SQL uses explicit ALGORITHM and LOCK clauses so an unsupported operation fails instead of silently switching to a more blocking strategy. If lock acquisition or the first rebuild fails, stop the sequence. If application latency or disk usage exceeds the agreed window budget, stop between tables and have the administrator assess the running operation before cancellation. A successful rebuild preserves rows. Backup recovery is the contingency for data loss or corruption.

Relevant code includes the Naomi status lookup in `scripts/naomi_checker_sources.php`, its caller in `scripts/naomi_bid_checker.py`, and the event writer and report in `scripts/task_flow_mysql_recorder.php`. The approved operational result is measured in bytes released and application readback.

## Database administrator preflight and execution

Use a privileged database session to capture file length and allocated bytes. Take the same readback after each successful rebuild.

```sql
SELECT NAME, FILE_SIZE, ALLOCATED_SIZE
FROM information_schema.INNODB_SYS_TABLESPACES
WHERE NAME IN ('koval_crm/ai_email_events', 'koval_crm/ai_task_flow_events');
```

Record the latest successful backup, its timestamp and restore route. Check data and temporary filesystem headroom, long-running transactions touching these tables, and baseline application response time. Record each table's definition, index columns, and a small sample of immutable event IDs with timestamps and payload hashes. The production version is 10.6.28 with file-per-table enabled, a 128 MiB online alter log limit, and both InnoDB defragmentation and optimize-fulltext-only disabled.

Use these commands individually after approval. Observe the email-events pilot before deciding whether to proceed. Compare the file allocation, sample readback, health, and new event writes after each rebuild. Keep production retention and index deployments separate from compaction.

```sql
ALTER TABLE koval_crm.ai_email_events WAIT 3
    FORCE, ALGORITHM=INPLACE, LOCK=NONE;
```

```sql
ALTER TABLE koval_crm.ai_task_flow_events WAIT 3
    FORCE, ALGORITHM=INPLACE, LOCK=NONE;
```

Explicit online DDL still requires metadata locks at the start and end of the operation. The lock wait cap applies to lock acquisition. The rebuild can take longer than the cap. Use the host I/O metrics and application response time to evaluate production impact, since the guest's reported disk latency was zero during the measured restart read spike. See the [MariaDB online DDL locking reference](https://mariadb.com/docs/server/server-usage/storage-engines/innodb/innodb-online-ddl/innodb-online-ddl-overview).

## December 7 implementation readback

- The production volume had 106,742,640,640 bytes available. MariaDB's table statistics reported 4.65 GiB of data plus indexes for Task Flow events and 0.74 GiB for email events. The application account received MariaDB error 1227 for physical allocation. The hosting account could read volume metrics, and the data directory permissions prevented physical file readback. The backup and physical-byte baseline require an administrator.
- A socket-only MariaDB 10.6.28 rehearsal used the production table definitions with synthetic rows. With a transaction holding a metadata lock, the test DDL failed with error 1205 at the requested lock wait. After releasing the lock, the email-events file went from 40 MiB to 10 MiB and Task Flow events went from 136 MiB to 36 MiB. Both retained the same row counts, content checksums, and index definitions. Production reclaim and runtime depend on physical allocation and write load.
- Adding an update-time index in the isolated fixture changed the Naomi plan from a table scan plus sort to an ordered index scan and returned the same 40 fixture rows. The top-N result at tied timestamps and the number of rows traversed on production-shaped data still need checking before proposing an index deployment.
- The staged PHP change adds an eight-second MariaDB statement limit to each Naomi source lookup. The existing subprocess times out at 45 seconds. Both original and bounded queries returned identical rows and order in a read-only production snapshot, with 40 work rows and 20 accounting rows. A separate short limit probe returned MariaDB timeout error 1969. The existing lookup failure path remains in use.
- Production rebuilds are pending explicit approval, the administrator's allocation and backup readback, and a quiet window. No production DDL or application deployment has run. After the pilot, record allocated bytes returned and determine whether to run the second table.

## December 7 pilot preflight after authorization to start

- At approximately 9:56 a.m. Central, production had 100 GiB available, three running database threads, and zero pending InnoDB reads, writes or row-lock waits in the sampled counters.
- The read-only integrity baseline sampled three oldest and three newest IDs per table and checked available index definitions. Email event IDs 1, 2, 3, 2572444, 2572443 and 2572442 produced sample digest `d4472d8187810dd89a6a2ee506abdd4c803779a6b441aebc87579b3bc5612294` and seven index parts. Task Flow event IDs 2, 3, 4, 2786150, 2786149 and 2786148 produced sample digest `9917cff7e2084712fdd2e1099f0211480480829fff19fdabd7855f29b83792b0` and four index parts. The digest uses SHA-256 of the JSON array of ID, logged timestamp and per-payload SHA-256. Reuse the same ID order and connection time zone for comparison.
- The application account again received MariaDB error 1227 on the physical allocation view. The hosting shell could verify its filesystem capacity but could neither traverse the schema directory nor read the backup logs. Account-level cPanel did not return a backup inventory, and WHM backup metadata was access-restricted. No backup or allocated byte count was verified through those routes.
- Next check is the existing DBA or hosting administrator's readback of physical allocated bytes and the latest restorable `koval_crm` backup. With that evidence, recheck workload and execute the email-events pilot during the maintenance window. Production DDL has not started.
