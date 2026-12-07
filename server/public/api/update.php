<?php
// The app asks for the newest version of its edition (licence key in X-License-Key).
declare(strict_types=1);
require __DIR__ . '/../_lib/core.php';

if (!config()) {
    json_out(['error' => 'not ready'], 503);
    exit;
}
if (!rate_ok('update', 120)) {
    too_many();
    exit;
}
$channel = (string) ($_GET['channel'] ?? 'stable');
$key = normalize_key($_SERVER['HTTP_X_LICENSE_KEY'] ?? '');
if (!may_use_channel($key, $channel)) {
    json_out(['error' => 'A valid licence is needed for updates.'], 403);
    exit;
}
$info = version_info($channel);
if (!$info) {
    json_out(['error' => 'No published version yet.'], 404);
    exit;
}
json_out($info);
