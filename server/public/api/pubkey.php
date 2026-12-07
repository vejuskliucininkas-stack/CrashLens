<?php
// The public half of the server's signing key. The .exe build puts it inside the
// app, so the app can tell real licence answers from fakes. (Public by design.)
declare(strict_types=1);
require __DIR__ . '/../_lib/core.php';

if (!config()) {
    json_out(['error' => 'not ready'], 503);
    exit;
}
json_out(['alg' => 'ed25519', 'key' => public_key_b64()]);
