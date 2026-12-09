<?php
// Stripe tells us about finished payments here, so the key is created and emailed
// even if the buyer closes the browser before the thank-you page.
declare(strict_types=1);
require __DIR__ . '/_lib/core.php';

$cfg = config();
if (!$cfg) {
    http_response_code(503);
    exit;
}
$payload = (string) file_get_contents('php://input');
if (!webhook_is_genuine($payload, (string) ($_SERVER['HTTP_STRIPE_SIGNATURE'] ?? ''), (string) $cfg['webhook_secret'])) {
    http_response_code(400);
    echo 'bad signature';
    exit;
}
$event = json_decode($payload, true);
$type = $event['type'] ?? '';
if (in_array($type, ['checkout.session.completed', 'checkout.session.async_payment_succeeded'], true)) {
    $session = $event['data']['object'] ?? [];
    if (($session['payment_status'] ?? '') === 'paid') {
        $lic = issue_license($session);
        if (!(int) $lic['emailed'] && $lic['email'] && send_key_email($lic['email'], $lic['key'])) {
            db()->prepare('UPDATE licenses SET emailed = 1 WHERE key = ?')->execute([$lic['key']]);
        }
    }
} elseif ($type === 'charge.refunded') {
    // Refunded: the licence stops working.
    $pi = $event['data']['object']['payment_intent'] ?? '';
    if ($pi) {
        try {
            $sessions = stripe('GET', '/v1/checkout/sessions', ['payment_intent' => $pi, 'limit' => 1]);
            $sid = $sessions['data'][0]['id'] ?? '';
            if ($sid) {
                db()->prepare('UPDATE licenses SET revoked = 1 WHERE session_id = ?')->execute([$sid]);
            }
        } catch (Throwable $e) {
            error_log('webhook refund: ' . $e->getMessage());
        }
    }
}
json_out(['received' => true]);
