<?php
// Owner tools (Dev app and the phone app): only with an owner licence key.
declare(strict_types=1);
require __DIR__ . '/../_lib/core.php';

header('Access-Control-Allow-Origin: ' . (config()['site_url'] ?? 'https://codestore.lt'));
if (!config()) {
    json_out(['ok' => false, 'message' => 'not ready'], 503);
    exit;
}
if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
    json_out(['ok' => false, 'message' => 'Use POST.'], 405);
    exit;
}
// Only from our own pages or the app (browsers send Origin on cross-site calls).
$origin = (string) ($_SERVER['HTTP_ORIGIN'] ?? '');
if ($origin !== '' && rtrim($origin, '/') !== rtrim(site_url(''), '/')) {
    json_out(['ok' => false, 'message' => 'Not allowed.'], 403);
    exit;
}
// 5 wrong owner keys from one place = locked out for an hour.
if (hits('admin-fail') >= 5) {
    too_many();
    exit;
}
$key = normalize_key($_SERVER['HTTP_X_LICENSE_KEY'] ?? '');
if (!is_owner_key($key)) {
    rate_ok('admin-fail', 5);
    usleep(500000); // slow down guessing
    json_out(['ok' => false, 'message' => 'Owner key needed.'], 403);
    exit;
}
if (!rate_ok('admin', 300)) {
    too_many();
    exit;
}
$in = json_decode((string) file_get_contents('php://input'), true);
$in = is_array($in) ? $in : [];
switch ((string) ($in['action'] ?? '')) {
    case 'stats':
        json_out(['ok' => true] + stats());
        break;
    case 'versions':
        $pick = fn ($v) => $v ? ['build' => $v['build'] ?? null, 'version' => $v['version'] ?? null, 'notes' => $v['notes'] ?? ''] : null;
        json_out(['ok' => true, 'dev' => $pick(version_info('dev')), 'stable' => $pick(version_info('stable'))]);
        break;
    case 'grant':
        $lic = grant_license((string) ($in['email'] ?? ''), (string) ($in['note'] ?? ''));
        json_out(['ok' => true, 'key' => $lic['key'], 'emailed' => (string) $lic['email'] !== '']);
        break;
    case 'revoke':
        $target = normalize_key((string) ($in['key'] ?? ''));
        $st = db()->prepare('UPDATE licenses SET revoked = 1 WHERE key = ?');
        $st->execute([$target]);
        json_out(['ok' => $st->rowCount() > 0, 'message' => $st->rowCount() ? 'Licence switched off.' : 'No such licence.']);
        break;
    case 'restore':
        $target = normalize_key((string) ($in['key'] ?? ''));
        $st = db()->prepare('UPDATE licenses SET revoked = 0 WHERE key = ?');
        $st->execute([$target]);
        json_out(['ok' => $st->rowCount() > 0, 'message' => $st->rowCount() ? 'Licence switched on again.' : 'No such licence.']);
        break;
    case 'publish':
        [$ok, $msg] = publish_to_everyone((string) ($in['notes'] ?? ''));
        json_out(['ok' => $ok, 'message' => $msg], $ok ? 200 : 502);
        break;
    default:
        json_out(['ok' => false, 'message' => 'Unknown action.'], 400);
}
