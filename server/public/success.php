<?php
// Back from Stripe: check the payment, then show the licence key and the download.
declare(strict_types=1);
require __DIR__ . '/_lib/core.php';

if (!config()) {
    not_ready();
    exit;
}
if (!rate_ok('success', 60)) {
    too_many(false);
    exit;
}
$sid = (string) ($_GET['session_id'] ?? '');
if (!preg_match('/^cs_[A-Za-z0-9_]{10,200}$/', $sid)) {
    page('Not found', '<h1>Nothing to show here</h1><p>This page opens after paying for CrashLens.</p><p><a class="btn" href="/buy.php">Buy CrashLens</a></p>', 404);
    exit;
}
try {
    $session = stripe('GET', '/v1/checkout/sessions/' . rawurlencode($sid));
} catch (Throwable $e) {
    error_log('success.php: ' . $e->getMessage());
    page('Please wait', '<h1>Checking your payment…</h1><p>We couldn\'t confirm it just now. Refresh this page in a moment. Your key is also sent to your email.</p>', 502);
    exit;
}
if (($session['payment_status'] ?? '') !== 'paid') {
    page('Payment not finished', '<h1>The payment isn\'t finished</h1><p>Nothing was charged. You can try again.</p><p><a class="btn" href="/buy.php">Buy CrashLens</a></p>', 402);
    exit;
}
$lic = issue_license($session);
if (!(int) $lic['emailed'] && $lic['email'] && send_key_email($lic['email'], $lic['key'])) {
    db()->prepare('UPDATE licenses SET emailed = 1 WHERE key = ?')->execute([$lic['key']]);
}
$download = 'download.php?t=' . make_token($lic['key']);
page('Thank you', '<h1>Thank you! CrashLens is yours.</h1>'
    . '<p>Here is your licence key. CrashLens asks for it the first time it opens.</p>'
    . '<div class="key" id="key">' . h($lic['key']) . '</div>'
    . '<p><a class="btn" href="' . h($download) . '">Download CrashLens</a></p>'
    . '<p>We also sent the key to <b>' . h($lic['email'] ?: 'your email') . '</b>. It works on up to ' . MAX_MACHINES . ' PCs and includes all updates.</p>'
    . '<p><a class="link" href="/">Back to CodeStore</a></p>');
