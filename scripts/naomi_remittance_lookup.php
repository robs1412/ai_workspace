#!/usr/bin/env php
<?php
declare(strict_types=1);
// Read-only exact-reference lookup. No invoice, payment, email or paid-marker writes.
if (PHP_SAPI !== 'cli') { http_response_code(403); exit; }
ob_start();
try {
    $payload=json_decode(stream_get_contents(STDIN),true,512,JSON_THROW_ON_ERROR);
    $refs=$payload['references'] ?? [];
    if (!is_array($refs) || count($refs)>150) throw new RuntimeException('Invalid reference count');
    foreach ($refs as $ref) if (!is_string($ref) || !preg_match('/^[A-Za-z0-9-]{4,31}$/',$ref)) throw new RuntimeException('Invalid reference');
    require '/Users/werkstatt/ops/bootstrap.php';
    $rows=[];
    if ($refs) {
        $p=get_event_pdo();
        $s=$p->prepare('SELECT portal_invoice_number,confirmed_order_id,customer_name,po_number,billed_total,paid_total,portal_status,source_pulled_at FROM koval_crm.order_satla_portal_invoice_readbacks WHERE portal_invoice_number IN ('.implode(',',array_fill(0,count($refs),'?')).') LIMIT 151');
        $s->execute($refs); $rows=$s->fetchAll(PDO::FETCH_ASSOC);
    }
    ob_end_clean();echo json_encode(['ok'=>true,'rows'=>$rows],JSON_THROW_ON_ERROR);
} catch (Throwable $error) { ob_end_clean();fwrite(STDERR,"Remittance reference lookup unavailable.\n");exit(1); }
