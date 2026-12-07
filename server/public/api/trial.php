<?php
// The app asks how many free trial days this PC has left (the first ask starts the trial).
declare(strict_types=1);
require __DIR__ . '/../_lib/core.php';

if (!config()) {
    json_out(['error' => 'not ready'], 503);
    exit;
}
if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
    json_out(['error' => 'Use POST.'], 405);
    exit;
}
if (!rate_ok('trial', 60)) {
    too_many();
    exit;
}
$in = json_decode((string) file_get_contents('php://input'), true);
$machine = is_array($in) ? (string) ($in['machine'] ?? '') : '';
[$left, $started] = trial_status($machine);
if ($started === '') {
    json_out(['error' => 'This PC could not be identified.'], 400);
    exit;
}
$out = ['days_left' => $left, 'started' => $started, 'trial_days' => TRIAL_DAYS,
    'token' => trial_token($machine, $started)];
$key = key_for_machine($machine);
if ($key !== '') {
    $out['key'] = $key; // bought from this PC: the app unlocks itself
    $out['licence_token'] = licence_token($key, $machine);
}
json_out($out);
