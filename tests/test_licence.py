"""The licence key: paid app, activated once, never locked out by a network problem."""

from __future__ import annotations

import json
from datetime import date

import pytest

from crashlens import license
from crashlens.core.settings import Settings


def poster(code, body):
    calls = []

    def post(url, data):
        calls.append((url, json.loads(data)))
        if isinstance(body, Exception):
            raise body
        return code, json.dumps(body).encode()

    post.calls = calls
    return post


@pytest.mark.parametrize(
    ("typed", "key"),
    [
        ("CL-ABCD-EFGH-JKLM-NPQR", "CL-ABCD-EFGH-JKLM-NPQR"),
        ("  cl-abcd-efgh-jklm-npqr ", "CL-ABCD-EFGH-JKLM-NPQR"),
        ("ABCD EFGH JKLM NPQR", "CL-ABCD-EFGH-JKLM-NPQR"),
        ("CL-ABCD-EFGH", ""),
        ("", ""),
        ("CL-ABCD-EFGH-JKLM-NPQ!", ""),
    ],
)
def test_keys_are_tidied_up(typed, key):
    assert license.normalize(typed) == key


def test_masked_hides_the_middle():
    assert license.masked("CL-ABCD-EFGH-JKLM-NPQR") == "CL-ABCD-••••-••••-NPQR"


def test_activation_sends_key_and_anonymous_pc_id():
    post = poster(200, {"ok": True, "message": "Activated."})
    result = license.activate("cl-abcd-efgh-jklm-npqr", post=post)
    assert result.ok and result.reachable
    url, sent = post.calls[0]
    assert url == "https://codestore.lt/api/license.php"
    assert sent["key"] == "CL-ABCD-EFGH-JKLM-NPQR" and len(sent["machine"]) == 32


def test_rejected_key_says_why():
    post = poster(403, {"ok": False, "message": "This licence is already used on 3 PCs."})
    result = license.activate("CL-ABCD-EFGH-JKLM-NPQR", machine="pc", post=post)
    assert not result.ok and result.reachable and "3 PCs" in result.message


def test_bad_key_is_not_even_sent():
    post = poster(200, {"ok": True})
    assert not license.activate("hello", post=post).ok
    assert post.calls == []


def test_network_problems_are_not_a_rejection():
    for post in (poster(0, OSError("down")), poster(503, {"error": "not ready"})):
        result = license.activate("CL-ABCD-EFGH-JKLM-NPQR", machine="pc", post=post)
        assert not result.ok and not result.reachable


def test_grace_period():
    assert license.grace_left("2026-12-01", date(2026, 12, 3)) == 5
    assert license.grace_left("2026-12-01", date(2026, 12, 30)) == 0
    assert license.grace_left("", date(2026, 12, 3)) == license.GRACE_DAYS


def test_only_real_exe_needs_a_licence():
    assert license.needs_licence(True, False)
    assert not license.needs_licence(False, False)  # running from source
    assert not license.needs_licence(True, True)  # demo mode


def test_machine_id_is_stable_and_anonymous():
    a, b = license.machine_id(), license.machine_id()
    assert a == b and len(a) == 32 and all(c in "0123456789abcdef" for c in a)


def test_licence_settings_roundtrip(tmp_path):
    path = tmp_path / "s.json"
    Settings(license_key="CL-ABCD-EFGH-JKLM-NPQR", license_ok=True, first_start="2026-12-07").save(
        path
    )
    s = Settings.load(path)
    assert (s.license_key, s.license_ok, s.first_start) == (
        "CL-ABCD-EFGH-JKLM-NPQR",
        True,
        "2026-12-07",
    )


def test_trial_from_the_shop_and_offline_fallback():
    t = license.trial(machine="pc", post=poster(200, {"days_left": 5}))
    assert t.days_left == 5 and t.reachable
    t = license.trial(
        machine="pc",
        post=poster(0, OSError("down")),
        first_start="2026-12-05",
        today=date(2026, 12, 7),
    )
    assert t.days_left == 5 and not t.reachable
    assert license.trial(machine="pc", post=poster(200, {"days_left": 99})).days_left == 7


def test_owner_tools_send_the_action():
    post = poster(200, {"ok": True, "key": "CL-GIFT-AAAA-BBBB-CCCC"})
    ans = license.admin("CL-OWNR-AAAA-BBBB-CCCC", "grant", post=post, email="a@b.lt")
    assert ans["ok"] and post.calls[0][1] == {"action": "grant", "email": "a@b.lt"}
    assert not license.admin("x", "stats", post=poster(0, OSError("down")))["ok"]
    assert "owner" in license.admin("x", "stats", post=poster(403, {"ok": False}))["message"]
