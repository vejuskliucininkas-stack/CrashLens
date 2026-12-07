<?php
// The .exe, only for a paid licence: a signed link (from the thank-you page or the
// email), or the app itself sending its key in the X-License-Key header.
declare(strict_types=1);
require __DIR__ . '/_lib/core.php';

if (!config()) {
    not_ready();
    exit;
}
$key = '';
$channel = 'stable';
if (isset($_GET['t'])) {
    $tok = check_token((string) $_GET['t']);
    if (!$tok) {
        page('Link expired', '<h1>This download link has expired</h1><p>Enter your email to get a fresh link and your key.</p><p><a class="btn" href="/recover.php">Get a new link</a></p>', 410);
        exit;
    }
    [$key, $channel] = $tok;
} else {
    $key = normalize_key($_SERVER['HTTP_X_LICENSE_KEY'] ?? '');
    $channel = (string) ($_GET['channel'] ?? 'stable');
}
if ($key === '' && !isset($_GET['t']) && !rate_ok('download', 20)) {
    http_response_code(429);
    header('Content-Type: text/plain; charset=utf-8');
    echo 'Too many downloads. Try again in an hour.';
    exit;
}
if (!may_use_channel($key, $channel)) {
    http_response_code(403);
    header('Content-Type: text/plain; charset=utf-8');
    echo 'A paid licence is needed to download CrashLens. Buy it at https://codestore.lt';
    exit;
}
if (!count_download($key)) {
    http_response_code(429);
    header('Content-Type: text/plain; charset=utf-8');
    echo 'Too many downloads today for this licence. Try again tomorrow.';
    exit;
}
stream_exe($channel);
