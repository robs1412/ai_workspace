#!/usr/bin/env php
<?php
declare(strict_types=1);

require_once '/Users/werkstatt/ops/config.php';
require_once '/Users/werkstatt/ops/bootstrap.php';

function paulina_week_day_id(string $date): int
{
    $timestamp = strtotime($date);
    if ($timestamp === false) {
        throw new RuntimeException('Invalid event date.');
    }
    return (int) date('N', $timestamp);
}

function paulina_google_token_user_id(PDO $pdo): ?int
{
    google_oauth_tokens_table_ready($pdo);
    $stmt = $pdo->query('SELECT user_id FROM ops_google_oauth_tokens ORDER BY updated_at DESC');
    foreach (($stmt ? $stmt->fetchAll(PDO::FETCH_ASSOC) : []) as $row) {
        $candidate = (int) ($row['user_id'] ?? 0);
        if ($candidate > 0 && google_oauth_has_user_token($candidate)) {
            return $candidate;
        }
    }
    return null;
}

function paulina_upsert_google_link(PDO $pdo, int $eventId, string $uid): void
{
    $pdo->exec("CREATE TABLE IF NOT EXISTS event_booking_google_links (
        event_booking_id INT NOT NULL,
        google_event_uid VARCHAR(255) NOT NULL,
        calendar_type VARCHAR(32) NOT NULL DEFAULT 'events',
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        PRIMARY KEY (event_booking_id),
        UNIQUE KEY ux_event_booking_google_uid (google_event_uid),
        CONSTRAINT fk_event_booking_google_links_event FOREIGN KEY (event_booking_id) REFERENCES event_bookings(id) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4");

    $cleanup = $pdo->prepare('DELETE FROM event_booking_google_links WHERE google_event_uid = ? AND event_booking_id <> ?');
    $cleanup->execute([$uid, $eventId]);

    $stmt = $pdo->prepare(
        'INSERT INTO event_booking_google_links (event_booking_id, google_event_uid, calendar_type)
         VALUES (?, ?, ?)
         ON DUPLICATE KEY UPDATE google_event_uid = VALUES(google_event_uid), calendar_type = VALUES(calendar_type), updated_at = CURRENT_TIMESTAMP'
    );
    $stmt->execute([$eventId, $uid, 'outreach']);
}

function paulina_write_json(string $path, array $payload): void
{
    $dir = dirname($path);
    if (!is_dir($dir) && !mkdir($dir, 0700, true) && !is_dir($dir)) {
        throw new RuntimeException('Unable to create National Outreach outbox.');
    }
    $json = json_encode($payload, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES);
    if (!is_string($json)) {
        throw new RuntimeException('Unable to encode completion draft.');
    }
    $tmp = $path . '.tmp';
    if (file_put_contents($tmp, $json . "\n", LOCK_EX) === false) {
        throw new RuntimeException('Unable to write completion draft.');
    }
    chmod($tmp, 0600);
    if (!rename($tmp, $path)) {
        throw new RuntimeException('Unable to install completion draft.');
    }
}

$eventPdo = get_event_pdo();
$trackPdo = get_tracktime_pdo();

$eventName = 'Paulina Meat Market Customer Appreciation Event';
$eventDate = '2026-09-12';
$eventStart = '10:00';
$eventEnd = '14:30';
$accountId = 44998;
$createdBy = 1332;
$eventHost = 1343;
$assignedUserId = 1274;
$cotGroupId = 169;
$sourceMessageId = '<CAHPmwzzM-EmqpG_b-FDc4t5rJuEMD2LZrGaydDDgg8Bh7VLPeA@mail.gmail.com>';
$sourceRef = 'cahpmwzzm-emqpg_b-fdc4t5rjuemd2lzrgaydddgg8bh7vlpea@mail.gmail.com';
$priorSourceMessageId = '<cahpmwzxxcobnvy6mo061tdr8=qo0hzrodc5xkvw-dvdimeyr0g@mail.gmail.com>';
$taskFlowKey = 'taskflow-fa442e3ca996896d';
$sessionId = '1600381f';
$location = 'Paulina Meat Market, 3501 N Lincoln Ave., Chicago, IL 60657';
$notes = implode("\n", [
    'Current source: Darla Swango email, subject "Paulina Meat Market event - Sept. 12", Message-ID ' . $sourceMessageId . '.',
    'Prior invitation source: ' . $priorSourceMessageId . '.',
    'Saturday, September 12, 2026. Setup starts at 10:00 AM; customer event runs 11:00 AM-2:30 PM.',
    'Sampling: Cranberry Gin, Bourbon, and Vodka, with lemonade and club soda mixers.',
    'Equipment: bring the KOVAL 10x10 tent and table.',
    'Coordinator: Vanessa Sterling. Darla Swango confirmed she is available and is assigned to the linked COTeam shift.',
    'Task Flow: ' . $taskFlowKey . '.',
]);
$importantInformation = 'Setup 10:00 AM; event 11:00 AM-2:30 PM. Darla Swango assigned. Bring Cranberry Gin, Bourbon, Vodka, lemonade, club soda, 10x10 tent, and table.';

$eventPdo->beginTransaction();
if (!$trackPdo->inTransaction()) {
    $trackPdo->beginTransaction();
}

try {
    ensure_event_bookings_important_information_column($eventPdo);
    ensure_event_bookings_max_capacity_column($eventPdo);
    ensure_event_bookings_pioneer_flag_column($eventPdo);
    ensure_event_shift_links_table($eventPdo);

    $dupeStmt = $eventPdo->prepare(
        "SELECT eb.id
           FROM event_bookings eb
           LEFT JOIN event_booking_accounts eba ON eba.event_booking_id = eb.id
          WHERE eb.event_date = ?
            AND (eba.account_id = ? OR eb.event_name LIKE ? OR eb.event_location LIKE ? OR eb.notes LIKE ?)
          ORDER BY eb.id DESC
          LIMIT 1"
    );
    $dupeStmt->execute([$eventDate, $accountId, '%Paulina%Customer Appreciation%', '%Paulina Meat%', '%' . $sourceMessageId . '%']);
    $eventId = (int) ($dupeStmt->fetchColumn() ?: 0);

    if ($eventId > 0) {
        $updateEvent = $eventPdo->prepare(
            'UPDATE event_bookings
                SET event_name = ?, event_date = ?, event_end_date = ?, event_category = ?,
                    event_location = ?, distributor_account_id = ?, start_time = ?, end_time = ?,
                    contact_name = ?, contact_email = ?, contact_phone = ?, estimated_guest_count = ?,
                    notes = ?, important_information = ?, event_host_user_id = ?, updated_at = CURRENT_TIMESTAMP
              WHERE id = ?'
        );
        $updateEvent->execute([
            $eventName,
            $eventDate,
            null,
            'Outreach',
            $location,
            $accountId,
            $eventStart,
            $eventEnd,
            'Darla Swango',
            'darla.swango@kovaldistillery.com',
            '',
            null,
            $notes,
            $importantInformation,
            $eventHost,
            $eventId,
        ]);
    } else {
        $insertEvent = $eventPdo->prepare(
            'INSERT INTO event_bookings (
                event_name, event_date, event_end_date, event_category, event_location, distributor_account_id,
                start_time, end_time, contact_name, contact_email, contact_phone, amount_paid,
                estimated_guest_count, actual_guest_count, max_capacity, notes, important_information,
                is_pioneer_tasting, rooms, google_drive_link, created_by, event_host_user_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)'
        );
        $insertEvent->execute([
            $eventName,
            $eventDate,
            null,
            'Outreach',
            $location,
            $accountId,
            $eventStart,
            $eventEnd,
            'Darla Swango',
            'darla.swango@kovaldistillery.com',
            '',
            0,
            null,
            null,
            null,
            $notes,
            $importantInformation,
            0,
            null,
            null,
            $createdBy,
            $eventHost,
        ]);
        $eventId = (int) $eventPdo->lastInsertId();
        if ($eventId <= 0) {
            throw new RuntimeException('Event insert did not return an id.');
        }
    }

    $accountExists = $eventPdo->prepare('SELECT 1 FROM event_booking_accounts WHERE event_booking_id = ? AND account_id = ? LIMIT 1');
    $accountExists->execute([$eventId, $accountId]);
    if (!$accountExists->fetchColumn()) {
        $eventPdo->prepare('INSERT INTO event_booking_accounts (event_booking_id, account_id) VALUES (?, ?)')->execute([$eventId, $accountId]);
    }

    $shiftLookup = $eventPdo->prepare('SELECT shift_id FROM event_booking_shift_links WHERE event_booking_id = ? ORDER BY id ASC LIMIT 1');
    $shiftLookup->execute([$eventId]);
    $shiftId = (int) ($shiftLookup->fetchColumn() ?: 0);
    $shiftNotes = 'Outreach: Paulina Meat Market Customer Appreciation Event - Darla Swango assigned; setup 10:00 AM; event 11:00 AM-2:30 PM; bring products, mixers, 10x10 tent, and table';
    if ($shiftId > 0) {
        $updateShift = $trackPdo->prepare(
            "UPDATE " . TRACKTIME_DB_NAME . ".shifts
                SET week_day_id = ?, start_date = ?, end_date = ?, start_time = ?, end_time = ?,
                    notes = ?, group_id = ?, account_id = ?, activity_id = 0, updated_by = ?
              WHERE id = ?"
        );
        $updateShift->execute([
            paulina_week_day_id($eventDate),
            $eventDate,
            $eventDate,
            $eventStart,
            $eventEnd,
            $shiftNotes,
            $cotGroupId,
            $accountId,
            $createdBy,
            $shiftId,
        ]);
    } else {
        $insertShift = $trackPdo->prepare(
            "INSERT INTO " . TRACKTIME_DB_NAME . ".shifts
             (parent_id, week_day_id, start_date, end_date, start_time, end_time, deleted, notes, is_template, group_id, account_id, activity_id, created_by, updated_by)
             VALUES (0, ?, ?, ?, ?, ?, 0, ?, 0, ?, ?, 0, ?, ?)"
        );
        $insertShift->execute([
            paulina_week_day_id($eventDate),
            $eventDate,
            $eventDate,
            $eventStart,
            $eventEnd,
            $shiftNotes,
            $cotGroupId,
            $accountId,
            $createdBy,
            $createdBy,
        ]);
        $shiftId = (int) $trackPdo->lastInsertId();
        if ($shiftId <= 0) {
            throw new RuntimeException('Shift insert did not return an id.');
        }
        $eventPdo->prepare('INSERT INTO event_booking_shift_links (event_booking_id, shift_id, created_by) VALUES (?, ?, ?)')->execute([$eventId, $shiftId, $createdBy]);
    }

    $trackPdo->prepare("DELETE FROM " . TRACKTIME_DB_NAME . ".shift2user WHERE shift_id = ? AND user_id <> ?")->execute([$shiftId, $assignedUserId]);
    $assignmentExists = $trackPdo->prepare(
        "SELECT 1 FROM " . TRACKTIME_DB_NAME . ".shift2user WHERE shift_id = ? AND user_id = ? LIMIT 1"
    );
    $assignmentExists->execute([$shiftId, $assignedUserId]);
    if (!$assignmentExists->fetchColumn()) {
        $trackPdo->prepare(
            "INSERT INTO " . TRACKTIME_DB_NAME . ".shift2user (shift_id, user_id) VALUES (?, ?)"
        )->execute([$shiftId, $assignedUserId]);
    }

    if ($trackPdo->inTransaction()) {
        $trackPdo->commit();
    }
    if ($eventPdo->inTransaction()) {
        $eventPdo->commit();
    }
} catch (Throwable $e) {
    if ($trackPdo->inTransaction()) {
        $trackPdo->rollBack();
    }
    if ($eventPdo->inTransaction()) {
        $eventPdo->rollBack();
    }
    fwrite(STDERR, $e->getMessage() . "\n");
    exit(1);
}

$googleSync = ['attempted' => false, 'status' => 'not_attempted', 'uid' => ''];
try {
    $tokenUserId = paulina_google_token_user_id($eventPdo);
    if ($tokenUserId === null) {
        throw new RuntimeException('No usable Google OAuth refresh token user found.');
    }
    $eventStmt = $eventPdo->prepare('SELECT * FROM event_bookings WHERE id = ?');
    $eventStmt->execute([$eventId]);
    $eventRow = $eventStmt->fetch(PDO::FETCH_ASSOC);
    if (!is_array($eventRow)) {
        throw new RuntimeException('Unable to read event for Google sync.');
    }
    $uid = 'ops-outreach-' . $eventId . '@koval-distillery.com';
    $payload = google_calendar_build_event_payload($eventRow, $uid);
    $payload['status'] = 'confirmed';
    $calendarId = google_calendar_outreach_id();
    $existing = google_calendar_find_event_by_icaluid($calendarId, $uid, true, $tokenUserId);
    if (is_array($existing) && !empty($existing['id'])) {
        $resp = google_calendar_request(
            'PATCH',
            'calendars/' . rawurlencode($calendarId) . '/events/' . rawurlencode((string) $existing['id']),
            [],
            $payload,
            $tokenUserId
        );
        $operation = 'patched';
    } else {
        $resp = google_calendar_request(
            'POST',
            'calendars/' . rawurlencode($calendarId) . '/events',
            [],
            $payload,
            $tokenUserId
        );
        $operation = 'created';
    }
    if (empty($resp['success'])) {
        throw new RuntimeException((string) ($resp['error'] ?? 'Google Calendar request failed.'));
    }
    paulina_upsert_google_link($eventPdo, $eventId, $uid);
    $googleSync = ['attempted' => true, 'status' => $operation, 'uid' => $uid];
} catch (Throwable $e) {
    $googleSync = ['attempted' => true, 'status' => 'failed', 'error' => $e->getMessage(), 'uid' => ''];
}

$readback = $eventPdo->prepare(
    "SELECT eb.id, eb.event_name, eb.event_date, eb.start_time, eb.end_time, eb.event_category,
            eb.event_location, eb.distributor_account_id, eb.contact_name, eb.contact_email,
            eb.event_host_user_id, l.shift_id, s.start_time AS shift_start, s.end_time AS shift_end,
            s.group_id, COUNT(s2u.user_id) AS assigned_user_count,
            GROUP_CONCAT(CONCAT_WS(' ', vu.first_name, vu.last_name) ORDER BY vu.id SEPARATOR ', ') AS assigned_users,
            gl.google_event_uid, gl.calendar_type
       FROM event_bookings eb
       LEFT JOIN event_booking_shift_links l ON l.event_booking_id = eb.id
       LEFT JOIN " . TRACKTIME_DB_NAME . ".shifts s ON s.id = l.shift_id
       LEFT JOIN " . TRACKTIME_DB_NAME . ".shift2user s2u ON s2u.shift_id = s.id
       LEFT JOIN koval_crm.vtiger_users vu ON vu.id = s2u.user_id
       LEFT JOIN event_booking_google_links gl ON gl.event_booking_id = eb.id
      WHERE eb.id = ?
      GROUP BY eb.id, l.shift_id, s.start_time, s.end_time, s.group_id, gl.google_event_uid, gl.calendar_type"
);
$readback->execute([$eventId]);
$row = $readback->fetch(PDO::FETCH_ASSOC);
if (!is_array($row)
    || (string) ($row['end_time'] ?? '') !== '14:30:00'
    || (string) ($row['shift_end'] ?? '') !== '14:30:00'
    || (int) ($row['assigned_user_count'] ?? 0) !== 1
    || trim((string) ($row['assigned_users'] ?? '')) !== 'Darla Swango') {
    throw new RuntimeException('Live event or Darla assignment readback did not match the current source.');
}

$opsUrl = 'https://www.koval-distillery.com/ops/index.php?view=outreach_detail&id=' . $eventId;
$proofMarker = 'PAULINA_CUSTOMER_APPRECIATION_20260912_EVENT_' . $eventId . '_SHIFT_' . $shiftId;
$verification = 'OPS Outreach event ' . $eventId . ', linked COTeam shift ' . $shiftId
    . ', and Darla Swango user ' . $assignedUserId
    . ' read back for 2026-09-12 10:00-14:30; Google UID '
    . ($googleSync['uid'] ?? '') . ' ' . ($googleSync['status'] ?? 'unknown') . '.';
$draftPath = '';
if (($googleSync['status'] ?? '') !== 'failed') {
    $taskPacket = [
        'source_ref' => $sourceRef,
        'dedupe_key' => $taskFlowKey,
        'intake_channel' => 'email:nationaloutreach',
        'requester' => 'Darla Swango <darla.swango@kovaldistillery.com>',
        'owner_lane' => 'outreach-coordinator',
        'responsible_worker_or_persona' => 'vanessa.sterling@kovaldistillery.com',
        'workspaceboard_session' => $sessionId,
        'ops_portal_or_domain_task' => 'OPS Outreach event ' . $eventId . ' / TrackTime shift ' . $shiftId,
        'status' => 'reported',
        'scheduled_action' => 'Updated the Paulina Meat Market event details and assigned Darla Swango.',
        'calendar_event' => (string) ($googleSync['uid'] ?? ''),
        'source_links' => 'Paulina Meat Market event - Sept. 12; ' . $opsUrl,
        'approval_gates' => 'routine-if-clear',
        'verification_readback' => $verification,
        'papers_projection' => 'not_required_event_execution',
        'next_update' => 'Update the existing event if later logistics change; do not create a duplicate.',
        'requested_deliverable' => 'Record the September 12 Paulina Meat Market event details and Darla availability.',
        'human_owner_or_recipient' => 'Darla Swango; Vanessa Sterling; Mark DeSimone; Robert Birnecker; Sonat Birnecker',
        'output_channel' => 'email + OPS + Outreach Google Calendar + Task Flow + Workspaceboard',
        'proof_required' => 'OPS event/shift/assignment/calendar readback plus sent Message-ID and source archive proof',
        'owner_question_required' => 'false',
    ];
    $draftPath = '/Users/admin/.nationaloutreach-launch/state/outbox/' . $taskFlowKey . '-paulina-completion.approved.json';
    paulina_write_json($draftPath, [
        'from' => 'vanessa.sterling@kovaldistillery.com',
        'from_name' => 'Vanessa Sterling',
        'to' => ['darla.swango@kovaldistillery.com'],
        'cc' => ['mark@kovaldistillery.com', 'robert@kovaldistillery.com', 'sonat@kovaldistillery.com'],
        'subject' => 'Re: Paulina Meat Market event - Sept. 12',
        'body' => implode("\n", [
            'Hi Darla,',
            '',
            'Confirmed. I updated the Paulina Meat Market Customer Appreciation Event in OPS for Saturday, September 12, and assigned you to the linked COTeam shift.',
            '',
            'Setup starts at 10:00 AM, and the event runs from 11:00 AM to 2:30 PM. I also recorded Cranberry Gin, Bourbon, Vodka, lemonade, club soda, the 10x10 tent, and the table in the event notes.',
            '',
            'OPS Hub entry:',
            $opsUrl,
            '',
            'Best,',
            '',
            'Vanessa',
            '',
            'Vanessa Sterling',
            'Outreach Coordinator',
            'KOVAL Distillery',
            '4241 N Ravenswood Ave',
            'Chicago, IL 60613',
            '312 878 7988',
            'http://www.koval-distillery.com',
            '',
            'X | Instagram | Facebook',
        ]),
        'in_reply_to' => $sourceMessageId,
        'references' => $sourceMessageId,
        'source_ref' => $sourceRef,
        'task_packet' => $taskPacket,
    ]);
}

echo json_encode([
    'event' => $row,
    'google_sync' => $googleSync,
    'ops_url' => $opsUrl,
    'draft' => basename($draftPath),
    'verification' => $verification,
    'proof_marker' => $proofMarker,
], JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES) . "\n";
