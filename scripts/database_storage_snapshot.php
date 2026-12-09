<?php
declare(strict_types=1);
require_once '/Users/werkstatt/ops/bootstrap.php';
$pdo = get_event_pdo();
$query = $pdo->query("SELECT CONCAT(TABLE_SCHEMA,'.',TABLE_NAME), COALESCE(DATA_LENGTH,0)+COALESCE(INDEX_LENGTH,0)
    FROM information_schema.TABLES WHERE TABLE_TYPE='BASE TABLE'
    AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')");
echo json_encode($query->fetchAll(PDO::FETCH_KEY_PAIR), JSON_THROW_ON_ERROR);
