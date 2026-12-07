<?php
/**
 * CodeStore shop: shared code for buying, licences, downloads and updates.
 *
 * Secrets (the Stripe keys) live in config.php OUTSIDE the public web folder:
 *   domains/codestore.lt/codestore-private/config.php
 * The licence database is kept next to it. Nothing secret is ever in this repo.
 */
declare(strict_types=1);

const PRICE_CENTS = 399;            // 3,99 EUR
const CURRENCY = 'eur';
const PRODUCT_NAME = 'CrashLens';
const MAX_MACHINES = 3;             // one licence works on up to 3 PCs
const TRIAL_DAYS = 7;               // free trial, counted per PC
const REPO = 'vejuskliucininkas-stack/CrashLens';
const RELEASE_TAG = ['stable' => 'latest', 'dev' => 'dev'];
const EXE_NAME = ['stable' => 'CrashLens.exe', 'dev' => 'CrashLens-Dev.exe'];
const KEY_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'; // no 0/O, 1/I

function private_dir(): string
{
    $env = getenv('CODESTORE_PRIVATE');
    return $env ? rtrim($env, '/') : dirname(__DIR__, 2) . '/codestore-private';
}

/** The settings, or null while the owner hasn't set up payments yet. */
function config(): ?array
{
    static $cfg = false;
    if ($cfg !== false) {
        return $cfg;
    }
    $file = private_dir() . '/config.php';
    if (!is_file($file)) {
        return $cfg = null;
    }
    $loaded = require $file;
    if (!is_array($loaded) || empty($loaded['stripe_secret']) || empty($loaded['token_secret'])) {
        return $cfg = null;
    }
    return $cfg = $loaded + [
        'site_url' => 'https://codestore.lt',
        'mail_from' => 'CodeStore <noreply@codestore.lt>',
        'webhook_secret' => '',
        'owner_keys' => [],
        'stripe_api' => 'https://api.stripe.com',
        'github' => 'https://github.com',
        'github_api' => 'https://api.github.com',
        'github_token' => '',   // read-only token, needed once the GitHub repository is private
    ];
}

function site_url(string $path = ''): string
{
    $base = config()['site_url'] ?? 'https://codestore.lt';
    return rtrim($base, '/') . '/' . ltrim($path, '/');
}

// ------------------------------------------------------------------ database

function db(): PDO
{
    static $pdo = null;
    if ($pdo) {
        return $pdo;
    }
    $dir = private_dir() . '/data';
    if (!is_dir($dir)) {
        mkdir($dir, 0700, true);
    }
    $pdo = new PDO('sqlite:' . $dir . '/licenses.sqlite');
    $pdo->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);
    $pdo->setAttribute(PDO::ATTR_DEFAULT_FETCH_MODE, PDO::FETCH_ASSOC);
    $pdo->exec('PRAGMA journal_mode=WAL');
    $pdo->exec('CREATE TABLE IF NOT EXISTS licenses (
        key TEXT PRIMARY KEY,
        session_id TEXT UNIQUE,
        email TEXT,
        amount INTEGER,
        currency TEXT,
        created TEXT NOT NULL,
        emailed INTEGER NOT NULL DEFAULT 0,
        revoked INTEGER NOT NULL DEFAULT 0
    )');
    $pdo->exec('CREATE TABLE IF NOT EXISTS machines (
        key TEXT NOT NULL,
        machine TEXT NOT NULL,
        first_seen TEXT NOT NULL,
        last_seen TEXT NOT NULL,
        PRIMARY KEY (key, machine)
    )');
    $cols = array_column($pdo->query('PRAGMA table_info(licenses)')->fetchAll(), 'name');
    if (!in_array('kind', $cols, true)) {
        $pdo->exec("ALTER TABLE licenses ADD COLUMN kind TEXT NOT NULL DEFAULT 'paid'");
    }
    if (!in_array('note', $cols, true)) {
        $pdo->exec('ALTER TABLE licenses ADD COLUMN note TEXT');
    }
    $pdo->exec('CREATE TABLE IF NOT EXISTS trials (machine TEXT PRIMARY KEY, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL)');
    $pdo->exec('CREATE TABLE IF NOT EXISTS hits (who TEXT NOT NULL, bucket TEXT NOT NULL, slot INTEGER NOT NULL, count INTEGER NOT NULL, PRIMARY KEY (who, bucket, slot))');
    $pdo->exec('CREATE TABLE IF NOT EXISTS downloads (key TEXT NOT NULL, day TEXT NOT NULL, count INTEGER NOT NULL, PRIMARY KEY (key, day))');
    return $pdo;
}

function now(): string
{
    return gmdate('Y-m-d H:i:s');
}

// ------------------------------------------------------------------ security: rate limits

function client_ip(): string
{
    return (string) ($_SERVER['REMOTE_ADDR'] ?? '0.0.0.0');
}

/**
 * Count one hit for this visitor in a bucket; false when over the limit.
 * Visitors are stored as a salted hash, never as their IP address.
 */
function rate_ok(string $bucket, int $limit, int $window = 3600): bool
{
    $pdo = db();
    $who = hash_hmac('sha256', client_ip(), (string) (config()['token_secret'] ?? 'x'));
    $slot = intdiv(time(), $window);
    $pdo->prepare('INSERT INTO hits (who, bucket, slot, count) VALUES (?, ?, ?, 1)
        ON CONFLICT(who, bucket, slot) DO UPDATE SET count = count + 1')->execute([$who, $bucket, $slot]);
    if (random_int(1, 200) === 1) {
        $pdo->prepare('DELETE FROM hits WHERE slot < ?')->execute([$slot - 48]);
    }
    $st = $pdo->prepare('SELECT count FROM hits WHERE who = ? AND bucket = ? AND slot = ?');
    $st->execute([$who, $bucket, $slot]);
    return (int) $st->fetch()['count'] <= $limit;
}

function hits(string $bucket, int $window = 3600): int
{
    $who = hash_hmac('sha256', client_ip(), (string) (config()['token_secret'] ?? 'x'));
    $st = db()->prepare('SELECT count FROM hits WHERE who = ? AND bucket = ? AND slot = ?');
    $st->execute([$who, $bucket, intdiv(time(), $window)]);
    $row = $st->fetch();
    return $row ? (int) $row['count'] : 0;
}

function too_many(bool $json = true): void
{
    header('Retry-After: 3600');
    if ($json) {
        json_out(['ok' => false, 'message' => 'Too many tries. Please wait an hour and try again.'], 429);
    } else {
        page('Slow down', '<h1>Too many tries</h1><p>Please wait an hour and try again.</p>', 429);
    }
}

// ------------------------------------------------------------------ security: signed answers

/**
 * The server's own signing key pair (Ed25519), made on first use and kept in the
 * private folder. The app has the PUBLIC half built in, so a fake server or an
 * edited settings file can't pretend a licence or trial is valid.
 */
function signing_keypair(): string
{
    static $kp = null;
    if ($kp !== null) {
        return $kp;
    }
    $file = private_dir() . '/data/signing.key';
    if (is_file($file)) {
        $kp = base64_decode((string) file_get_contents($file), true) ?: '';
        if (strlen($kp) === SODIUM_CRYPTO_SIGN_KEYPAIRBYTES) {
            return $kp;
        }
    }
    db(); // makes the data folder
    $kp = sodium_crypto_sign_keypair();
    file_put_contents($file, base64_encode($kp), LOCK_EX);
    @chmod($file, 0600);
    return $kp;
}

function public_key_b64(): string
{
    return base64_encode(sodium_crypto_sign_publickey(signing_keypair()));
}

/** "payload.signature" (both base64url); payload is JSON. */
function sign_token(array $payload): string
{
    $payload['iat'] = time();
    $json = json_encode($payload, JSON_UNESCAPED_SLASHES);
    $sig = sodium_crypto_sign_detached($json, sodium_crypto_sign_secretkey(signing_keypair()));
    return b64url($json) . '.' . b64url($sig);
}

function licence_token(string $key, string $machine): string
{
    return sign_token([
        't' => 'licence',
        'key' => $key,
        'machine' => clean_machine($machine),
        'owner' => is_owner_key($key),
        'exp' => time() + 30 * 86400, // works 30 days offline, renewed when online
    ]);
}

function trial_token(string $machine, string $started): string
{
    $until = gmdate('Y-m-d', strtotime($started . ' UTC') + TRIAL_DAYS * 86400);
    return sign_token(['t' => 'trial', 'machine' => clean_machine($machine), 'until' => $until, 'exp' => time() + 30 * 86400]);
}

// ------------------------------------------------------------------ licence keys

function new_key(): string
{
    $groups = [];
    for ($g = 0; $g < 4; $g++) {
        $s = '';
        for ($i = 0; $i < 4; $i++) {
            $s .= KEY_ALPHABET[random_int(0, strlen(KEY_ALPHABET) - 1)];
        }
        $groups[] = $s;
    }
    return 'CL-' . implode('-', $groups);
}

function normalize_key(?string $key): string
{
    $key = strtoupper(trim((string) $key));
    return preg_match('/^CL-[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}$/', $key) ? $key : '';
}

function is_owner_key(string $key): bool
{
    if ($key === '') {
        return false;
    }
    foreach (config()['owner_keys'] ?? [] as $owner) {
        if (hash_equals(normalize_key((string) $owner), $key)) {
            return true;
        }
    }
    foreach (config()['owner_key_hashes'] ?? [] as $hash) {
        if (hash_equals(strtolower((string) $hash), hash('sha256', $key))) {
            return true;
        }
    }
    return false;
}

/** A key that was paid for (or an owner key) and isn't revoked. */
function key_is_valid(string $key): bool
{
    if ($key === '') {
        return false;
    }
    if (is_owner_key($key)) {
        return true;
    }
    $st = db()->prepare('SELECT revoked FROM licenses WHERE key = ?');
    $st->execute([$key]);
    $row = $st->fetch();
    return $row !== false && (int) $row['revoked'] === 0;
}

function may_use_channel(string $key, string $channel): bool
{
    if (!isset(RELEASE_TAG[$channel])) {
        return false;
    }
    // The public edition is free to download: without a key it runs as a 7-day
    // trial. Test (Dev) builds are only for the owner.
    return $channel === 'dev' ? is_owner_key($key) : true;
}

function clean_machine(string $machine): string
{
    return substr((string) preg_replace('/[^A-Za-z0-9_-]/', '', $machine), 0, 64);
}

/** The trial of this PC: [days_left, started]. The first ask starts it. */
function trial_status(string $machine): array
{
    $machine = clean_machine($machine);
    if ($machine === '') {
        return [0, ''];
    }
    $pdo = db();
    $st = $pdo->prepare('SELECT first_seen FROM trials WHERE machine = ?');
    $st->execute([$machine]);
    $row = $st->fetch();
    if (!$row) {
        $pdo->prepare('INSERT OR IGNORE INTO trials (machine, first_seen, last_seen) VALUES (?, ?, ?)')
            ->execute([$machine, now(), now()]);
        return [TRIAL_DAYS, gmdate('Y-m-d')];
    }
    $pdo->prepare('UPDATE trials SET last_seen = ? WHERE machine = ?')->execute([now(), $machine]);
    $used = intdiv(time() - strtotime($row['first_seen'] . ' UTC'), 86400);
    return [max(0, TRIAL_DAYS - $used), substr($row['first_seen'], 0, 10)];
}

/** A licence the owner gives away for free. */
function grant_license(string $email = '', string $note = ''): array
{
    $email = filter_var(trim($email), FILTER_VALIDATE_EMAIL) ? trim($email) : '';
    $pdo = db();
    for ($try = 0; $try < 5; $try++) {
        $key = new_key();
        try {
            $pdo->prepare("INSERT INTO licenses (key, session_id, email, amount, currency, created, kind, note) VALUES (?, ?, ?, 0, 'eur', ?, 'free', ?)")
                ->execute([$key, 'free-' . bin2hex(random_bytes(8)), $email, now(), substr($note, 0, 200)]);
            break;
        } catch (PDOException $e) {
            continue;
        }
    }
    $st = $pdo->prepare('SELECT * FROM licenses WHERE key = ?');
    $st->execute([$key]);
    $row = $st->fetch();
    if ($email && send_key_email($email, $key, true)) {
        $pdo->prepare('UPDATE licenses SET emailed = 1 WHERE key = ?')->execute([$key]);
    }
    return $row;
}

function stats(): array
{
    $pdo = db();
    $one = fn (string $sql) => $pdo->query($sql)->fetch();
    $paid = $one("SELECT COUNT(*) AS n, COALESCE(SUM(amount), 0) AS cents FROM licenses WHERE kind = 'paid' AND revoked = 0");
    $free = $one("SELECT COUNT(*) AS n FROM licenses WHERE kind = 'free' AND revoked = 0");
    $refunded = $one('SELECT COUNT(*) AS n FROM licenses WHERE revoked = 1');
    $trials = $one('SELECT COUNT(*) AS n FROM trials');
    $week = $one("SELECT COUNT(*) AS n FROM trials WHERE first_seen >= datetime('now', '-7 days')");
    $pcs = $one('SELECT COUNT(*) AS n FROM machines');
    $recent = $pdo->query('SELECT key, email, amount, kind, note, created, revoked FROM licenses ORDER BY created DESC LIMIT 50')->fetchAll();
    return [
        'paid' => (int) $paid['n'],
        'revenue_eur' => round(((int) $paid['cents']) / 100, 2),
        'free' => (int) $free['n'],
        'refunded' => (int) $refunded['n'],
        'trials' => (int) $trials['n'],
        'trials_7d' => (int) $week['n'],
        'activated_pcs' => (int) $pcs['n'],
        'licences' => $recent,
    ];
}

/** Start GitHub's "Publish to everyone" workflow (needs a server-side token). */
function publish_to_everyone(string $notes): array
{
    $cfg = config();
    $token = (string) ($cfg['github_admin_token'] ?? '');
    if ($token === '') {
        return [false, 'Publishing from here is not switched on yet (no GitHub token on the server).'];
    }
    $ch = curl_init(rtrim($cfg['github_api'], '/') . '/repos/' . REPO . '/actions/workflows/publish.yml/dispatches');
    curl_setopt_array($ch, [
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_POST => true,
        CURLOPT_POSTFIELDS => json_encode(['ref' => 'main', 'inputs' => ['notes' => substr($notes, 0, 500)]]),
        CURLOPT_TIMEOUT => 20,
        CURLOPT_HTTPHEADER => [
            'User-Agent: CodeStore-shop',
            'Accept: application/vnd.github+json',
            'X-GitHub-Api-Version: 2022-11-28',
            'Authorization: Bearer ' . $token,
            'Content-Type: application/json',
        ],
    ]);
    curl_exec($ch);
    $code = (int) curl_getinfo($ch, CURLINFO_HTTP_CODE);
    curl_close($ch);
    return $code === 204
        ? [true, 'Publishing started. Everyone gets the update in about 2 minutes.']
        : [false, "GitHub didn't start publishing (error $code)."];
}

/** Record a PC using this key. Returns [ok, message]. */
function activate(string $key, string $machine): array
{
    if (!key_is_valid($key)) {
        return [false, 'This licence key is not valid. Check it, or buy CrashLens at codestore.lt.'];
    }
    $machine = clean_machine($machine);
    if ($machine === '') {
        return [false, 'This PC could not be identified.'];
    }
    if (is_owner_key($key)) {
        return [true, 'Activated (owner licence).'];
    }
    $pdo = db();
    $st = $pdo->prepare('SELECT 1 FROM machines WHERE key = ? AND machine = ?');
    $st->execute([$key, $machine]);
    if ($st->fetch()) {
        $pdo->prepare('UPDATE machines SET last_seen = ? WHERE key = ? AND machine = ?')->execute([now(), $key, $machine]);
        return [true, 'Activated.'];
    }
    $st = $pdo->prepare('SELECT COUNT(*) AS n FROM machines WHERE key = ?');
    $st->execute([$key]);
    if ((int) $st->fetch()['n'] >= MAX_MACHINES) {
        return [false, 'This licence is already used on ' . MAX_MACHINES . ' PCs. Each licence works on up to ' . MAX_MACHINES . '.'];
    }
    $pdo->prepare('INSERT INTO machines (key, machine, first_seen, last_seen) VALUES (?, ?, ?, ?)')
        ->execute([$key, $machine, now(), now()]);
    return [true, 'Activated.'];
}

/** Create the licence for a paid Stripe Checkout session (once per session). */
function issue_license(array $session): array
{
    $sid = (string) ($session['id'] ?? '');
    if ($sid === '' || ($session['payment_status'] ?? '') !== 'paid') {
        throw new RuntimeException('Session is not paid.');
    }
    $pdo = db();
    $st = $pdo->prepare('SELECT * FROM licenses WHERE session_id = ?');
    $st->execute([$sid]);
    if ($row = $st->fetch()) {
        return $row;
    }
    $email = (string) ($session['customer_details']['email'] ?? $session['customer_email'] ?? '');
    for ($try = 0; $try < 5; $try++) {
        $key = new_key();
        try {
            $pdo->prepare('INSERT INTO licenses (key, session_id, email, amount, currency, created) VALUES (?, ?, ?, ?, ?, ?)')
                ->execute([$key, $sid, $email, (int) ($session['amount_total'] ?? 0), (string) ($session['currency'] ?? ''), now()]);
            break;
        } catch (PDOException $e) {
            // Another request for the same session won the race: use its key.
            $st->execute([$sid]);
            if ($row = $st->fetch()) {
                return $row;
            }
        }
    }
    $st->execute([$sid]);
    $row = $st->fetch();
    // Bought from inside the app: unlock that PC straight away (no key typing).
    $machine = clean_machine((string) ($session['metadata']['machine'] ?? ''));
    if ($row && $machine !== '') {
        $pdo->prepare('INSERT OR IGNORE INTO machines (key, machine, first_seen, last_seen) VALUES (?, ?, ?, ?)')
            ->execute([$row['key'], $machine, now(), now()]);
    }
    return $row;
}

/** The active licence key already linked to this PC (bought from the app), or ''. */
function key_for_machine(string $machine): string
{
    $machine = clean_machine($machine);
    if ($machine === '') {
        return '';
    }
    $st = db()->prepare('SELECT m.key FROM machines m JOIN licenses l ON l.key = m.key
        WHERE m.machine = ? AND l.revoked = 0 ORDER BY m.first_seen DESC LIMIT 1');
    $st->execute([$machine]);
    $row = $st->fetch();
    return $row ? (string) $row['key'] : '';
}

// ------------------------------------------------------------------ Stripe

function stripe(string $method, string $path, array $params = []): array
{
    $cfg = config();
    $url = rtrim($cfg['stripe_api'], '/') . $path;
    $ch = curl_init();
    $opts = [
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_USERPWD => $cfg['stripe_secret'] . ':',
        CURLOPT_TIMEOUT => 25,
        CURLOPT_HTTPHEADER => ['Stripe-Version: 2024-06-20'],
    ];
    if ($method === 'POST') {
        $opts[CURLOPT_URL] = $url;
        $opts[CURLOPT_POST] = true;
        $opts[CURLOPT_POSTFIELDS] = http_build_query($params);
    } else {
        $opts[CURLOPT_URL] = $url . ($params ? '?' . http_build_query($params) : '');
    }
    curl_setopt_array($ch, $opts);
    $body = curl_exec($ch);
    $code = (int) curl_getinfo($ch, CURLINFO_HTTP_CODE);
    curl_close($ch);
    $data = is_string($body) ? json_decode($body, true) : null;
    if ($code >= 400 || !is_array($data)) {
        $msg = is_array($data) ? ($data['error']['message'] ?? 'error') : 'no answer';
        throw new RuntimeException("Stripe: $msg ($code)");
    }
    return $data;
}

function create_checkout(string $machine = ''): array
{
    return stripe('POST', '/v1/checkout/sessions', [
        'mode' => 'payment',
        'line_items' => [[
            'quantity' => 1,
            'price_data' => [
                'currency' => CURRENCY,
                'unit_amount' => PRICE_CENTS,
                'product_data' => [
                    'name' => PRODUCT_NAME,
                    'description' => 'PC doctor for Windows 11. One licence for up to 3 PCs, with all updates.',
                ],
            ],
        ]],
        'success_url' => site_url('success.php') . '?session_id={CHECKOUT_SESSION_ID}',
        'cancel_url' => site_url('/') . '#apps',
        'invoice_creation' => ['enabled' => 'true'],
        'allow_promotion_codes' => 'true',
        'metadata' => ['product' => 'crashlens', 'machine' => clean_machine($machine)],
    ]);
}

/** Check a Stripe webhook signature (header "t=...,v1=..."). */
function webhook_is_genuine(string $payload, string $header, string $secret, int $tolerance = 300): bool
{
    if ($secret === '' || $header === '') {
        return false;
    }
    $t = null;
    $sigs = [];
    foreach (explode(',', $header) as $part) {
        [$k, $v] = array_pad(explode('=', trim($part), 2), 2, '');
        if ($k === 't') {
            $t = (int) $v;
        } elseif ($k === 'v1') {
            $sigs[] = $v;
        }
    }
    if (!$t || !$sigs || abs(time() - $t) > $tolerance) {
        return false;
    }
    $expected = hash_hmac('sha256', $t . '.' . $payload, $secret);
    foreach ($sigs as $sig) {
        if (hash_equals($expected, $sig)) {
            return true;
        }
    }
    return false;
}

// ------------------------------------------------------------------ download tokens

function b64url(string $s): string
{
    return rtrim(strtr(base64_encode($s), '+/', '-_'), '=');
}

function make_token(string $key, string $channel = 'stable', int $ttl = 86400): string
{
    $exp = time() + $ttl;
    $data = "$key|$channel|$exp";
    return b64url($data . '|' . hash_hmac('sha256', $data, config()['token_secret']));
}

/** [key, channel] for a valid unexpired token, or null. */
function check_token(string $token): ?array
{
    $raw = base64_decode(strtr($token, '-_', '+/'), true);
    if ($raw === false) {
        return null;
    }
    $parts = explode('|', $raw);
    if (count($parts) !== 4) {
        return null;
    }
    [$key, $channel, $exp, $mac] = $parts;
    $good = hash_hmac('sha256', "$key|$channel|$exp", config()['token_secret']);
    if (!hash_equals($good, $mac) || (int) $exp < time()) {
        return null;
    }
    return [$key, $channel];
}

function count_download(string $key, int $limit = 30): bool
{
    if ($key === '' || is_owner_key($key)) {  // free trial downloads aren't counted per key
        return true;
    }
    $day = gmdate('Y-m-d');
    $pdo = db();
    $pdo->prepare('INSERT INTO downloads (key, day, count) VALUES (?, ?, 1)
        ON CONFLICT(key, day) DO UPDATE SET count = count + 1')->execute([$key, $day]);
    $st = $pdo->prepare('SELECT count FROM downloads WHERE key = ? AND day = ?');
    $st->execute([$key, $day]);
    return (int) $st->fetch()['count'] <= $limit;
}

// ------------------------------------------------------------------ files (served from GitHub releases, only after the key check)

/** Headers for GitHub: with a token, release files of a PRIVATE repository work too. */
function github_headers(bool $binary = false): array
{
    $h = ['User-Agent: CodeStore-shop'];
    $token = (string) (config()['github_token'] ?? '');
    if ($token !== '') {
        $h[] = 'Authorization: Bearer ' . $token;
        $h[] = 'X-GitHub-Api-Version: 2022-11-28';
        $h[] = $binary ? 'Accept: application/octet-stream' : 'Accept: application/vnd.github+json';
    }
    return $h;
}

/** Where to download a release file from (API asset URL when using a token). */
function release_url(string $channel, string $asset): ?string
{
    $cfg = config();
    if (($cfg['github_token'] ?? '') === '') {
        return rtrim($cfg['github'], '/') . '/' . REPO . '/releases/download/' . RELEASE_TAG[$channel] . '/' . rawurlencode($asset);
    }
    $list = fetch_text(rtrim($cfg['github_api'], '/') . '/repos/' . REPO . '/releases/tags/' . RELEASE_TAG[$channel], 2000000, false);
    $release = $list ? json_decode($list, true) : null;
    foreach (($release['assets'] ?? []) as $a) {
        if (($a['name'] ?? '') === $asset && !empty($a['url'])) {
            return (string) $a['url'];
        }
    }
    return null;
}

function fetch_text(?string $url, int $max = 65536, bool $binary = true): ?string
{
    if ($url === null) {
        return null;
    }
    $ch = curl_init($url);
    curl_setopt_array($ch, [
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_FOLLOWLOCATION => true,
        CURLOPT_MAXREDIRS => 5,
        CURLOPT_TIMEOUT => 20,
        CURLOPT_HTTPHEADER => github_headers($binary),
    ]);
    $body = curl_exec($ch);
    $code = (int) curl_getinfo($ch, CURLINFO_HTTP_CODE);
    curl_close($ch);
    return ($code === 200 && is_string($body) && strlen($body) <= $max) ? $body : null;
}

/** The current version.json of a channel (cached for 5 minutes). */
function version_info(string $channel): ?array
{
    $cache = private_dir() . '/data/version-' . $channel . '.json';
    if (is_file($cache) && filemtime($cache) > time() - 300) {
        $data = json_decode((string) file_get_contents($cache), true);
        if (is_array($data)) {
            return $data;
        }
    }
    $body = fetch_text(release_url($channel, 'version.json'));
    $data = $body ? json_decode($body, true) : null;
    if (!is_array($data)) {
        return null;
    }
    @file_put_contents($cache, json_encode($data));
    return $data;
}

function stream_exe(string $channel): void
{
    $asset = EXE_NAME[$channel];
    $url = release_url($channel, $asset);
    if ($url === null) {
        http_response_code(404);
        header('Content-Type: text/plain; charset=utf-8');
        echo 'This version is not published yet. Please try again later.';
        return;
    }
    $info = version_info($channel);
    @set_time_limit(0);
    while (ob_get_level()) {
        ob_end_clean();
    }
    header('Content-Type: application/vnd.microsoft.portable-executable');
    header('Content-Disposition: attachment; filename="' . $asset . '"');
    header('Cache-Control: no-store');
    header('X-Content-Type-Options: nosniff');
    if ($info && isset($info['size'])) {
        header('Content-Length: ' . (int) $info['size']);
    }
    $ch = curl_init($url);
    curl_setopt_array($ch, [
        CURLOPT_FOLLOWLOCATION => true,
        CURLOPT_MAXREDIRS => 5,
        CURLOPT_TIMEOUT => 600,
        CURLOPT_HTTPHEADER => github_headers(true),
        CURLOPT_WRITEFUNCTION => function ($ch, $chunk) {
            echo $chunk;
            flush();
            return strlen($chunk);
        },
    ]);
    curl_exec($ch);
    curl_close($ch);
}

// ------------------------------------------------------------------ email

function send_key_email(string $to, string $key, bool $gift = false): bool
{
    if (!filter_var($to, FILTER_VALIDATE_EMAIL)) {
        return false;
    }
    $link = site_url('download.php') . '?t=' . make_token($key, 'stable', 30 * 86400);
    $body = ($gift ? "You've been given CrashLens for free!\r\n\r\n" : "Thank you for buying CrashLens!\r\n\r\n")
        . "Your licence key:\r\n\r\n    $key\r\n\r\n"
        . "Download CrashLens (link works for 30 days):\r\n$link\r\n\r\n"
        . "Open CrashLens, paste the key when it asks, and you're done. The key works on up to "
        . MAX_MACHINES . " PCs and includes all updates.\r\n\r\n"
        . "Lost this email? Get your key again at " . site_url('recover.php') . "\r\n\r\nCodeStore\r\n";
    $from = config()['mail_from'];
    $headers = "From: $from\r\nContent-Type: text/plain; charset=UTF-8\r\n";
    if (getenv('CODESTORE_MAIL_LOG')) { // tests
        file_put_contents(getenv('CODESTORE_MAIL_LOG'), "$to\n$body\n", FILE_APPEND);
        return true;
    }
    return mail($to, $gift ? 'CrashLens is yours, free' : 'Your CrashLens licence key', $body, $headers);
}

// ------------------------------------------------------------------ output

function h(?string $s): string
{
    return htmlspecialchars((string) $s, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
}

function json_out(array $data, int $code = 200): void
{
    http_response_code($code);
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: no-store');
    echo json_encode($data);
}

function page(string $title, string $body, int $code = 200): void
{
    http_response_code($code);
    header('Content-Type: text/html; charset=utf-8');
    header('Cache-Control: no-store');
    header('Referrer-Policy: no-referrer');
    echo '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
        . '<title>' . h($title) . ' – CodeStore</title><link rel="icon" href="/assets/favicon.svg" type="image/svg+xml">'
        . '<link href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wdth,wght@12..96,75..100,400..800&display=swap" rel="stylesheet">'
        . '<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#06070d;color:#eef0ff;font-family:"Bricolage Grotesque",system-ui,sans-serif;font-size:18px;line-height:1.6;padding:24px}'
        . '.box{width:min(560px,100%);background:#0d0f1c;border:1px solid rgba(255,255,255,.09);border-radius:24px;padding:36px;box-shadow:-30px 40px 90px -50px rgba(255,59,92,.5),30px 50px 90px -50px rgba(59,130,255,.55)}'
        . 'h1{font-weight:800;font-size:34px;line-height:1.05;letter-spacing:-.03em;margin:0 0 12px}p{color:#9aa0c3;margin:0 0 16px}'
        . '.key{font-size:26px;font-weight:800;letter-spacing:.06em;background:#06070d;border:1px solid rgba(255,255,255,.14);border-radius:14px;padding:16px;text-align:center;color:#fff;margin:18px 0;user-select:all}'
        . '.btn{display:inline-flex;align-items:center;gap:10px;font:inherit;font-weight:700;text-decoration:none;padding:14px 24px;border-radius:14px;border:0;cursor:pointer;color:#06070d;background:linear-gradient(90deg,#ff3b5c,#22e58a 50%,#3b82ff)}'
        . '.link{color:#eef0ff}input{font:inherit;width:100%;padding:12px 14px;border-radius:12px;border:1px solid rgba(255,255,255,.15);background:#06070d;color:#fff;margin:0 0 14px}'
        . '.logo{display:flex;align-items:center;gap:10px;font-weight:800;font-size:20px;text-decoration:none;color:#fff;margin-bottom:26px}</style></head><body><main class="box">'
        . '<a class="logo" href="/"><img src="/assets/logo.svg" width="30" height="30" alt="">codestore</a>' . $body . '</main>'
        . '<span style="position:fixed;right:14px;bottom:10px;font-size:12px;color:rgba(238,240,255,.42)">built by plytasuja</span></body></html>';
}

function not_ready(): void
{
    page('Coming soon', '<h1>Payments are being set up</h1><p>Buying CrashLens opens very soon. Please come back a little later.</p><p><a class="link" href="/">Back to CodeStore</a></p>', 503);
}
