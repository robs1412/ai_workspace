<?php
declare(strict_types=1);

// Only the local accounting poll can request source evidence.
if (PHP_SAPI !== 'cli') {
    http_response_code(404);
    exit;
}
ini_set('display_errors', '0');
try {
    $input = json_decode(stream_get_contents(STDIN), true, 512, JSON_THROW_ON_ERROR);
    if (isset($input['order'])) {
        require_once '/Users/werkstatt/ops/bootstrap.php';
        $db = get_event_pdo();
        $query = $db->prepare("SELECT o.orderinc_number, o.po_number, o.distributor_id,
                o.fk_picklist_number, p.fk_invoice_number, h.QB_number, a.cf_586 AS category,
                COALESCE(s.enabled, 0) AS self_dist
            FROM koval_distillery.orderinc_history o
            LEFT JOIN koval_distillery.picklist_history p
              ON p.picklist_number=o.fk_picklist_number AND p.deleted=0
            LEFT JOIN koval_distillery.invoice_history h
              ON h.invoice_number=p.fk_invoice_number AND h.deleted=0
            LEFT JOIN koval_crm.vtiger_accountscf a ON a.accountid=o.distributor_id
            LEFT JOIN koval_crm.account_self_distribution s ON s.account_id=o.distributor_id
            WHERE o.orderinc_number=? AND o.deleted=0");
        $query->execute([(int)$input['order']]);
        $row = $query->fetch(PDO::FETCH_ASSOC);
        $lookup = $db->prepare('SELECT status FROM koval_crm.ai_task_flow_packets WHERE dedupe_key=?');
        $lookup->execute([$input['key']]);
        echo json_encode(['order' => $row, 'existing' => $lookup->fetchColumn()]);
        exit;
    }

    $root = '/Users/werkstatt/gmailconnector/gmail';
    require_once $root . '/lib/GmailApi.php';
    require_once $root . '/lib/ConnectedAccounts.php';
    $config = require $root . '/config.php';
    $gmail = new GmailApi($config);
    $accounts = new ConnectedAccounts($config);
    $owner = 'robert@kovaldistillery.com';
    foreach ($accounts->list() as $account) {
        if (strtolower($account['email']) === $owner) {
            $accounts->switchTo($gmail, $account['id']);
            break;
        }
    }
    if (strtolower($gmail->getProfile()['emailAddress'] ?? '') !== $owner) {
        throw new RuntimeException('Mailbox identity unavailable');
    }
    $known = array_fill_keys($input['known'], true);
    $query = 'in:inbox from:zachary.johnson@kovaldistillery.com {invoiced invoice invoicing}';
    $page = null;
    $unseen = [];
    $ids = [];
    do {
        $result = $gmail->listMessages($query, $page, 100);
        foreach ($result['messages'] ?? [] as $message) {
            $id = $message['id'];
            $ids[] = $id;
            if (!isset($known[$id]) && count($unseen) < 10) {
                $unseen[$id] = base64_encode($gmail->getMessageRawRfc822($id));
            }
        }
        $page = $result['nextPageToken'] ?? null;
    } while ($page);
    echo json_encode(['ids' => $ids, 'messages' => (object)$unseen], JSON_THROW_ON_ERROR);
} catch (Throwable $error) {
    exit(1);
}
