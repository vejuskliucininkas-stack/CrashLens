<?php
// Lost key: send it again to the email used when buying.
declare(strict_types=1);
require __DIR__ . '/_lib/core.php';

if (!config()) {
    not_ready();
    exit;
}
$form = '<form method="post"><input type="email" name="email" required placeholder="The email you used when buying" autocomplete="email">'
    . '<div style="position:absolute;left:-9999px" aria-hidden="true"><input name="website" tabindex="-1" autocomplete="off"></div>'
    . '<button class="btn" type="submit">Send my key</button></form>';
if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
    page('Get your key again', '<h1>Get your key again</h1><p>Enter the email you used when buying. We send your licence key and a fresh download link to it.</p>' . $form);
    exit;
}
if (!rate_ok('recover', 5)) {
    too_many(false);
    exit;
}
$email = trim((string) ($_POST['email'] ?? ''));
$bot = trim((string) ($_POST['website'] ?? '')) !== ''; // hidden field only bots fill in
if (!$bot && filter_var($email, FILTER_VALIDATE_EMAIL)) {
    $st = db()->prepare('SELECT key FROM licenses WHERE lower(email) = lower(?) AND revoked = 0 ORDER BY created DESC LIMIT 1');
    $st->execute([$email]);
    if ($row = $st->fetch()) {
        send_key_email($email, $row['key']);
    }
}
// Same answer either way, so nobody can test which emails bought.
page('Check your email', '<h1>Check your email</h1><p>If that email bought CrashLens, the key and a download link are on their way. Check the spam folder too.</p><p><a class="link" href="/">Back to CodeStore</a></p>');
