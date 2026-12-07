<?php
// "Buy CrashLens" -> Stripe Checkout (3,99 EUR).
declare(strict_types=1);
require __DIR__ . '/_lib/core.php';

if (!config()) {
    not_ready();
    exit;
}
if (!rate_ok('buy', 30)) {
    too_many(false);
    exit;
}
try {
    $session = create_checkout((string) ($_GET['m'] ?? ''));
    header('Location: ' . $session['url'], true, 303);
} catch (Throwable $e) {
    error_log('buy.php: ' . $e->getMessage());
    page('Something went wrong', '<h1>Checkout didn\'t open</h1><p>The payment page couldn\'t be reached just now. Nothing was charged. Please try again in a minute.</p><p><a class="btn" href="/buy.php">Try again</a></p>', 502);
}
