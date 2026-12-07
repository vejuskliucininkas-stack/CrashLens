"""End-to-end tests of the codestore.lt shop (PHP), with a pretend Stripe and GitHub.

Runs the real PHP files with PHP's built-in web server. Needs `php` (with curl and
pdo_sqlite) on PATH; skipped otherwise.
"""

from __future__ import annotations

import hashlib
import hmac
import http.server
import json
import shutil
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

PUBLIC = Path(__file__).resolve().parents[1] / "public"
EXE = b"MZ" + b"x" * 4000
WEBHOOK_SECRET = "whsec_test_secret"
OWNER = "CL-OWNR-AAAA-BBBB-CCCC"

pytestmark = pytest.mark.skipif(shutil.which("php") is None, reason="php not installed")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def path_is_dispatch(path: str) -> bool:
    return path.endswith("/actions/workflows/publish.yml/dispatches")


class Fake(http.server.BaseHTTPRequestHandler):
    """Pretend Stripe API and GitHub releases."""

    sessions: dict = {}
    machines: dict = {}
    dispatched: list = []
    paid = True

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):  # noqa: N802 - http.server API
        if path_is_dispatch(self.path):
            n = int(self.headers.get("Content-Length", 0))
            Fake.dispatched.append(json.loads(self.rfile.read(n)))
            ok = self.headers.get("Authorization") == "Bearer gh_admin"
            self.send_response(204 if ok else 401)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return None
        if self.path == "/v1/checkout/sessions":
            n = int(self.headers.get("Content-Length", 0))
            form = urllib.parse.parse_qs(self.rfile.read(n).decode())
            assert form["line_items[0][price_data][unit_amount]"] == ["399"]
            assert form["line_items[0][price_data][currency]"] == ["eur"]
            assert self.headers.get("Authorization", "").startswith("Basic ")
            sid = f"cs_test_{len(Fake.sessions):04d}abcdefghij"
            Fake.sessions[sid] = form
            Fake.machines[sid] = form.get("metadata[machine]", [""])[0]
            return self.send(200, {"id": sid, "url": f"https://checkout.stripe.test/{sid}"})
        self.send(404, {"error": {"message": "nope"}})

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        if path.startswith("/v1/checkout/sessions/"):
            sid = path.rsplit("/", 1)[1]
            if sid not in Fake.sessions:
                return self.send(404, {"error": {"message": "No such session"}})
            return self.send(
                200,
                {
                    "id": sid,
                    "payment_status": "paid" if Fake.paid else "unpaid",
                    "customer_details": {"email": "buyer@example.com"},
                    "amount_total": 399,
                    "currency": "eur",
                    "metadata": {"machine": Fake.machines.get(sid, "")},
                },
            )
        if path == "/v1/checkout/sessions":
            sid = next(iter(Fake.sessions))
            return self.send(200, {"data": [{"id": sid}]})
        api = "/repos/vejuskliucininkas-stack/CrashLens/releases/tags/"
        if path.startswith(api):
            if self.headers.get("Authorization") != "Bearer ghp_fake":
                return self.send(404, {"message": "Not Found"})  # private repo
            tag = path[len(api) :]
            exe = "CrashLens.exe" if tag == "latest" else "CrashLens-Dev.exe"
            host = f"http://127.0.0.1:{self.server.server_port}"
            return self.send(
                200,
                {
                    "assets": [
                        {"name": "version.json", "url": f"{host}/assets/{tag}/version.json"},
                        {"name": exe, "url": f"{host}/assets/{tag}/{exe}"},
                    ]
                },
            )
        if path.startswith("/assets/"):
            ok = self.headers.get("Authorization") == "Bearer ghp_fake"
            if not ok or self.headers.get("Accept") != "application/octet-stream":
                return self.send(404, {"message": "Not Found"})
            _, _, tag, name = path.split("/", 3)
            path = f"/vejuskliucininkas-stack/CrashLens/releases/download/{tag}/{name}"
        for tag, exe in (("latest", "CrashLens.exe"), ("dev", "CrashLens-Dev.exe")):
            base = f"/vejuskliucininkas-stack/CrashLens/releases/download/{tag}/"
            if path == base + "version.json":
                return self.send(
                    200,
                    {
                        "channel": "stable" if tag == "latest" else "dev",
                        "version": "0.3.0",
                        "build": 40,
                        "asset": exe,
                        "size": len(EXE),
                        "sha256": hashlib.sha256(EXE).hexdigest(),
                    },
                )
            if path == base + exe:
                return self.send(200, EXE, "application/octet-stream")
        self.send(404, {"error": {"message": "not found"}})


@pytest.fixture
def shop(tmp_path):
    Fake.sessions = {}
    Fake.machines = {}
    Fake.dispatched = []
    Fake.paid = True
    fake_port = free_port()
    fake = http.server.ThreadingHTTPServer(("127.0.0.1", fake_port), Fake)
    threading.Thread(target=fake.serve_forever, daemon=True).start()
    private = tmp_path / "codestore-private"
    private.mkdir()
    port = free_port()
    (private / "config.php").write_text(
        "<?php return [\n"
        "  'stripe_secret' => 'sk_test_fake',\n"
        f"  'webhook_secret' => '{WEBHOOK_SECRET}',\n"
        "  'token_secret' => 'tok_secret_for_tests',\n"
        f"  'site_url' => 'http://127.0.0.1:{port}',\n"
        f"  'owner_keys' => ['{OWNER}'],\n"
        f"  'stripe_api' => 'http://127.0.0.1:{fake_port}',\n"
        f"  'github' => 'http://127.0.0.1:{fake_port}',\n"
        f"  'github_api' => 'http://127.0.0.1:{fake_port}',\n"
        "  'github_admin_token' => 'gh_admin',\n"
        "];\n"
    )
    mail = tmp_path / "mail.log"
    env = {
        "CODESTORE_PRIVATE": str(private),
        "CODESTORE_MAIL_LOG": str(mail),
        "PATH": "/usr/bin:/bin:/usr/local/bin",
    }
    proc = subprocess.Popen(
        ["php", "-S", f"127.0.0.1:{port}", "-t", str(PUBLIC)],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.1)
    yield {"url": f"http://127.0.0.1:{port}", "private": private, "mail": mail}
    proc.terminate()
    proc.wait(5)
    fake.shutdown()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def get(url, headers=None, data=None, method=None):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    opener = urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(req, timeout=15) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def buy(shop):
    code, headers, _ = get(shop["url"] + "/buy.php")
    assert code == 303 and headers["Location"].startswith("https://checkout.stripe.test/")
    sid = headers["Location"].rsplit("/", 1)[1]
    code, _, body = get(shop["url"] + f"/success.php?session_id={sid}")
    assert code == 200, body
    html = body.decode()
    key = html.split('id="key">', 1)[1].split("<", 1)[0]
    link = html.split('href="download.php?t=', 1)[1].split('"', 1)[0]
    return sid, key, link, html


def test_buying_gives_a_key_a_download_and_an_email(shop):
    sid, key, link, html = buy(shop)
    assert key.startswith("CL-") and len(key) == 22
    assert "buyer@example.com" in html
    code, headers, body = get(shop["url"] + "/download.php?t=" + link)
    assert code == 200 and body == EXE
    assert 'filename="CrashLens.exe"' in headers["Content-Disposition"]
    assert key in shop["mail"].read_text()
    # Reloading the thank-you page shows the same key and sends no second email
    _, key2, _, _ = buy_again(shop, sid)
    assert key2 == key
    assert shop["mail"].read_text().count(key) == 1


def buy_again(shop, sid):
    code, _, body = get(shop["url"] + f"/success.php?session_id={sid}")
    html = body.decode()
    return sid, html.split('id="key">', 1)[1].split("<", 1)[0], None, html


def test_trial_download_is_free_but_test_builds_are_not(shop):
    # The public edition downloads freely: without a key it runs as a 7-day trial.
    code, headers, body = get(shop["url"] + "/download.php")
    assert code == 200 and body == EXE
    code, _, body = get(shop["url"] + "/download.php?channel=dev")
    assert code == 403 and body != EXE
    code, _, _ = get(shop["url"] + "/download.php?t=forged")
    assert code == 410


def test_unpaid_or_unknown_session_gets_no_key(shop):
    code, headers, _ = get(shop["url"] + "/buy.php")
    sid = headers["Location"].rsplit("/", 1)[1]
    Fake.paid = False
    code, _, body = get(shop["url"] + f"/success.php?session_id={sid}")
    assert code == 402 and b"CL-" not in body
    code, _, _ = get(shop["url"] + "/success.php?session_id=cs_test_doesnotexist123")
    assert code == 502
    code, _, _ = get(shop["url"] + "/success.php?session_id=../../etc")
    assert code == 404


def activate(shop, key, machine):
    data = json.dumps({"key": key, "machine": machine}).encode()
    code, _, body = get(
        shop["url"] + "/api/license.php", {"Content-Type": "application/json"}, data
    )
    return code, json.loads(body)


def test_licence_works_on_three_pcs(shop):
    _, key, _, _ = buy(shop)
    for pc in ("pc1", "pc2", "pc3", "pc1"):
        code, ans = activate(shop, key, pc)
        assert code == 200 and ans["ok"], ans
    code, ans = activate(shop, key, "pc4")
    assert code == 403 and "3 PCs" in ans["message"]
    code, ans = activate(shop, "CL-FAKE-FAKE-FAKE-FAKE", "pc1")
    assert code == 403 and not ans["ok"]


def test_updates_need_a_licence_and_dev_needs_the_owner(shop):
    _, key, _, _ = buy(shop)
    code, _, body = get(shop["url"] + "/api/update.php?channel=stable", {"X-License-Key": key})
    assert code == 200 and json.loads(body)["build"] == 40
    code, _, _ = get(shop["url"] + "/api/update.php?channel=stable")
    assert code == 200  # trial copies get updates too
    code, _, _ = get(shop["url"] + "/api/update.php?channel=dev", {"X-License-Key": key})
    assert code == 403  # buyers don't get test builds
    code, _, body = get(shop["url"] + "/api/update.php?channel=dev", {"X-License-Key": OWNER})
    assert code == 200 and json.loads(body)["asset"] == "CrashLens-Dev.exe"
    code, _, body = get(shop["url"] + "/download.php?channel=stable", {"X-License-Key": key})
    assert code == 200 and body == EXE
    code, _, body = get(shop["url"] + "/download.php?channel=dev", {"X-License-Key": OWNER})
    assert code == 200 and body == EXE


def sign(payload: bytes, secret=WEBHOOK_SECRET, t=None):
    t = t or int(time.time())
    sig = hmac.new(secret.encode(), f"{t}.".encode() + payload, hashlib.sha256).hexdigest()
    return f"t={t},v1={sig}"


def test_webhook_creates_and_emails_key_and_refund_revokes(shop):
    event = json.dumps(
        {
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": "cs_test_webhook0000000001",
                    "payment_status": "paid",
                    "customer_details": {"email": "hook@example.com"},
                    "amount_total": 399,
                    "currency": "eur",
                }
            },
        }
    ).encode()
    code, _, _ = get(shop["url"] + "/webhook.php", {"Stripe-Signature": "t=1,v1=bad"}, event)
    assert code == 400
    code, _, _ = get(
        shop["url"] + "/webhook.php",
        {"Stripe-Signature": sign(event, t=int(time.time()) - 3600)},
        event,
    )
    assert code == 400  # too old: replayed
    code, _, _ = get(shop["url"] + "/webhook.php", {"Stripe-Signature": sign(event)}, event)
    assert code == 200
    mail = shop["mail"].read_text()
    assert "hook@example.com" in mail
    key = mail.split("Your licence key:", 1)[1].split()[0]
    assert activate(shop, key, "pc1")[1]["ok"]
    # refund of that payment -> key stops working
    Fake.sessions = {"cs_test_webhook0000000001": {}}
    refund = json.dumps(
        {"type": "charge.refunded", "data": {"object": {"payment_intent": "pi_1"}}}
    ).encode()
    code, _, _ = get(shop["url"] + "/webhook.php", {"Stripe-Signature": sign(refund)}, refund)
    assert code == 200
    assert not activate(shop, key, "pc1")[1]["ok"]


def test_recover_sends_key_without_revealing_who_bought(shop):
    _, key, _, _ = buy(shop)
    before = shop["mail"].read_text()
    data = urllib.parse.urlencode({"email": "BUYER@example.com"}).encode()
    form = {"Content-Type": "application/x-www-form-urlencoded"}
    code, _, a = get(shop["url"] + "/recover.php", form, data)
    assert code == 200 and shop["mail"].read_text().count(key) == before.count(key) + 1
    data = urllib.parse.urlencode({"email": "nobody@example.com"}).encode()
    code, _, b = get(shop["url"] + "/recover.php", form, data)
    assert code == 200 and a == b


def test_private_repo_with_token(shop):
    cfg = shop["private"] / "config.php"
    port = cfg.read_text().split("'github' => 'http://127.0.0.1:", 1)[1].split("'", 1)[0]
    cfg.write_text(
        cfg.read_text().replace(
            "];",
            f"  'github_token' => 'ghp_fake',\n  'github_api' => 'http://127.0.0.1:{port}',\n];",
        )
    )
    _, key, link, _ = buy(shop)
    code, _, body = get(shop["url"] + "/download.php?t=" + link)
    assert code == 200 and body == EXE
    code, _, body = get(shop["url"] + "/api/update.php?channel=dev", {"X-License-Key": OWNER})
    assert code == 200 and json.loads(body)["build"] == 40


def test_without_config_nothing_is_sold(shop):
    (shop["private"] / "config.php").unlink()
    code, _, body = get(shop["url"] + "/buy.php")
    assert code == 503 and b"being set up" in body


def test_code_folder_is_blocked_and_prints_nothing(shop):
    assert (PUBLIC / "_lib" / ".htaccess").read_text().strip() == "Require all denied"
    # Even where .htaccess is ignored, opening the code file shows nothing.
    code, _, body = get(shop["url"] + "/_lib/core.php")
    assert body.strip() == b""


def post_json(shop, path, payload, key=None):
    headers = {"Content-Type": "application/json"}
    if key:
        headers["X-License-Key"] = key
    code, _, body = get(shop["url"] + path, headers, json.dumps(payload).encode())
    return code, json.loads(body)


def test_trial_is_seven_days_per_pc_and_cannot_be_restarted(shop):
    code, ans = post_json(shop, "/api/trial.php", {"machine": "pc-a"})
    assert code == 200 and ans["days_left"] == 7
    # pretend the trial started 5 days ago
    import sqlite3

    db = sqlite3.connect(shop["private"] / "data" / "licenses.sqlite")
    db.execute("UPDATE trials SET first_seen = datetime('now', '-5 days') WHERE machine = 'pc-a'")
    db.commit()
    assert post_json(shop, "/api/trial.php", {"machine": "pc-a"})[1]["days_left"] == 2
    db.execute("UPDATE trials SET first_seen = datetime('now', '-30 days') WHERE machine = 'pc-a'")
    db.commit()
    db.close()
    assert post_json(shop, "/api/trial.php", {"machine": "pc-a"})[1]["days_left"] == 0
    assert post_json(shop, "/api/trial.php", {"machine": "pc-b"})[1]["days_left"] == 7
    assert post_json(shop, "/api/trial.php", {"machine": "!!"})[0] == 400


def test_owner_tools_need_the_owner_key(shop):
    _, key, _, _ = buy(shop)
    for k in (None, key, "CL-FAKE-FAKE-FAKE-FAKE"):
        assert post_json(shop, "/api/admin.php", {"action": "stats"}, k)[0] == 403


def test_owner_gives_free_licence_and_sees_stats(shop):
    buy(shop)
    code, ans = post_json(
        shop,
        "/api/admin.php",
        {"action": "grant", "email": "friend@example.com", "note": "Tomas"},
        OWNER,
    )
    assert code == 200 and ans["key"].startswith("CL-") and ans["emailed"]
    free = ans["key"]
    assert "for free" in shop["mail"].read_text()
    assert activate(shop, free, "friend-pc")[1]["ok"]
    post_json(shop, "/api/trial.php", {"machine": "x"})
    code, st = post_json(shop, "/api/admin.php", {"action": "stats"}, OWNER)
    assert st["paid"] == 1 and st["revenue_eur"] == 3.99 and st["free"] == 1 and st["trials"] == 1
    assert {row["kind"] for row in st["licences"]} == {"paid", "free"}
    # switch it off and on again
    assert post_json(shop, "/api/admin.php", {"action": "revoke", "key": free}, OWNER)[1]["ok"]
    assert not activate(shop, free, "friend-pc")[1]["ok"]
    assert post_json(shop, "/api/admin.php", {"action": "restore", "key": free}, OWNER)[1]["ok"]
    assert activate(shop, free, "friend-pc")[1]["ok"]


def test_owner_publishes_to_everyone(shop):
    code, ans = post_json(
        shop, "/api/admin.php", {"action": "publish", "notes": "Faster scans"}, OWNER
    )
    assert code == 200 and ans["ok"]
    assert Fake.dispatched == [{"ref": "main", "inputs": {"notes": "Faster scans"}}]


def test_phone_admin_app_is_served(shop):
    code, _, body = get(shop["url"] + "/admin/index.html")
    assert code == 200 and b"Owner sign in" in body and b"noindex" in body
    code, _, body = get(shop["url"] + "/admin/manifest.webmanifest")
    assert code == 200 and json.loads(body)["start_url"] == "/admin/"


def test_buying_from_inside_the_app_unlocks_that_pc_by_itself(shop):
    # before buying: trial, no key
    assert "key" not in post_json(shop, "/api/trial.php", {"machine": "my-pc-123"})[1]
    code, headers, _ = get(shop["url"] + "/buy.php?m=my-pc-123")
    sid = headers["Location"].rsplit("/", 1)[1]
    code, _, body = get(shop["url"] + f"/success.php?session_id={sid}")
    key = body.decode().split('id="key">', 1)[1].split("<", 1)[0]
    # the app asks again and gets its key - no typing
    ans = post_json(shop, "/api/trial.php", {"machine": "my-pc-123"})[1]
    assert ans["key"] == key
    assert "key" not in post_json(shop, "/api/trial.php", {"machine": "other-pc"})[1]


# ---------------------------------------------------------------- security


def pubkey(shop):
    code, _, body = get(shop["url"] + "/api/pubkey.php")
    assert code == 200
    return json.loads(body)["key"]


def test_signed_licence_is_checked_by_the_app(shop, monkeypatch):
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
    from crashlens import buildinfo, license

    pk = pubkey(shop)
    _, key, _, _ = buy(shop)
    code, ans = activate(shop, key, "pc-1")
    token = ans["token"]
    # genuine, for this PC
    assert license.read_token(token, "licence", "pc-1", pk)["key"] == key
    # another PC, wrong kind, expired, tampered, wrong server key: all refused
    assert license.read_token(token, "licence", "pc-2", pk) is None
    assert license.read_token(token, "trial", "pc-1", pk) is None
    assert license.read_token(token, "licence", "pc-1", pk, now=time.time() + 40 * 86400) is None
    body, sig = token.split(".")
    forged = (
        license.base64.urlsafe_b64encode(
            license._b64url(body).replace(key.encode(), b"CL-FREE-FREE-FREE-FREE")
        )
        .decode()
        .rstrip("=")
    )
    assert license.read_token(forged + "." + sig, "licence", "pc-1", pk) is None
    other = "A" * 43 + "="
    assert license.read_token(token, "licence", "pc-1", other) is None
    # editing settings by hand doesn't unlock anything once signing is on
    monkeypatch.setattr(buildinfo, "SIGNING_KEY", pk)
    assert license.licence_valid(key, token, "pc-1")
    assert not license.licence_valid(key, "", "pc-1")
    assert not license.licence_valid("CL-FREE-FREE-FREE-FREE", token, "pc-1")


def test_trial_answer_is_signed_and_bought_in_app_comes_with_licence(shop, monkeypatch):
    from crashlens import buildinfo, license

    pk = pubkey(shop)
    monkeypatch.setattr(buildinfo, "SIGNING_KEY", pk)

    def post(url, body):
        path = url.split("codestore.lt", 1)[1]
        code, _, raw = get(shop["url"] + path, {"Content-Type": "application/json"}, body)
        return code, raw

    t = license.trial(machine="pc-z", post=post)
    assert t.reachable and t.days_left == 7 and t.token

    # offline later: the saved signed answer still counts
    def down(url, body):
        raise OSError("offline")

    assert license.trial(machine="pc-z", post=down, saved_token=t.token).days_left == 7
    # a made-up saved answer doesn't
    assert license.trial(machine="pc-z", post=down, saved_token="abc.def").days_left == 0
    # buying from the app: the trial answer carries a signed licence
    _, headers, _ = get(shop["url"] + "/buy.php?m=pc-z")
    sid = headers["Location"].rsplit("/", 1)[1]
    get(shop["url"] + f"/success.php?session_id={sid}")
    t = license.trial(machine="pc-z", post=post)
    assert t.key and license.licence_valid(t.key, t.licence_token, "pc-z")


def test_clock_cannot_be_turned_back():
    from datetime import date

    from crashlens import license

    assert license.safe_today("2026-12-20", date(2026, 12, 1)) == date(2026, 12, 20)
    assert license.safe_today("2026-12-01", date(2026, 12, 9)) == date(2026, 12, 9)


def test_activation_guessing_is_rate_limited(shop):
    codes = [activate(shop, f"CL-AAAA-BBBB-CCCC-{i:04d}", "pc")[0] for i in range(22)]
    assert codes[:20] == [403] * 20 and codes[-1] == 429


def test_admin_locks_after_five_wrong_keys(shop):
    for _ in range(5):
        assert (
            post_json(shop, "/api/admin.php", {"action": "stats"}, "CL-AAAA-AAAA-AAAA-AAAA")[0]
            == 403
        )
    # now even the right key is refused for an hour from this place
    assert post_json(shop, "/api/admin.php", {"action": "stats"}, OWNER)[0] == 429


def test_admin_refuses_other_websites(shop):
    headers = {
        "Content-Type": "application/json",
        "X-License-Key": OWNER,
        "Origin": "https://evil.example",
    }
    code, _, _ = get(
        shop["url"] + "/api/admin.php", headers, json.dumps({"action": "stats"}).encode()
    )
    assert code == 403


def test_bots_filling_the_hidden_field_get_nothing(shop):
    _, key, _, _ = buy(shop)
    before = shop["mail"].read_text()
    form = {"Content-Type": "application/x-www-form-urlencoded"}
    data = urllib.parse.urlencode({"email": "buyer@example.com", "website": "spam"}).encode()
    code, _, _ = get(shop["url"] + "/recover.php", form, data)
    assert code == 200 and shop["mail"].read_text() == before


def test_lost_key_form_is_rate_limited(shop):
    form = {"Content-Type": "application/x-www-form-urlencoded"}
    data = urllib.parse.urlencode({"email": "x@example.com"}).encode()
    codes = [get(shop["url"] + "/recover.php", form, data)[0] for _ in range(6)]
    assert codes[:5] == [200] * 5 and codes[5] == 429


def test_security_headers_are_configured():
    rules = (PUBLIC / ".htaccess").read_text()
    for header in (
        "Content-Security-Policy",
        "Strict-Transport-Security",
        "X-Frame-Options",
        "nosniff",
    ):
        assert header in rules
    assert "frame-ancestors 'none'" in rules and "wp-login" in rules
