<?php
// The app activates its licence key here: POST key + machine id.
declare(strict_types=1);
require __DIR__ . '/../_lib/core.php';

if (!config()) {
    json_out(['ok' => false, 'message' => 'Licences are not available right now. Try again later.'], 503);
    exit;
}
if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
    json_out(['ok' => false, 'message' => 'Use POST.'], 405);
    exit;
}
$in = json_decode((string) file_get_contents('php://input'), true);
if (!is_array($in)) {
    $in = $_POST;
}
$key = normalize_key($in['key'] ?? '');
[$ok, $msg] = activate($key, (string) ($in['machine'] ?? ''));
json_out(['ok' => $ok, 'message' => $msg, 'owner' => $ok && is_owner_key($key)], $ok ? 200 : 403);
