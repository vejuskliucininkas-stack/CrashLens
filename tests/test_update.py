"""Self-update: strict checks on what is downloaded and how it is installed."""

from __future__ import annotations

import base64
import hashlib
import json

import pytest

from crashlens import buildinfo, update
from crashlens.core.settings import Settings

EXE = b"MZ" + b"x" * 5000


def feed(**over):
    data = {
        "channel": "stable",
        "version": "0.3.0",
        "build": 57,
        "commit": "a" * 40,
        "asset": "CrashLens.exe",
        "sha256": hashlib.sha256(EXE).hexdigest(),
        "size": len(EXE),
        "notes": "Faster scans.",
        "date": "2026-11-28",
    }
    data.update(over)
    return data


def fetcher(data):
    def fetch(url):
        assert url == update.feed_url("stable")
        return json.dumps(data).encode()

    return fetch


def test_source_copy_is_its_own_edition():
    assert buildinfo.CHANNEL == "source"
    assert buildinfo.APP_NAME == "CrashLens"
    assert not update.can_self_update()
    assert update.check("source", 0) is None  # never asks the internet


def test_check_finds_newer_and_ignores_same_or_older():
    info = update.check("stable", 50, fetcher(feed()))
    assert info is not None and info.build == 57 and info.label == "0.3.0 (build 57)"
    assert info.url == "https://codestore.lt/download.php?channel=stable"
    assert update.check("stable", 57, fetcher(feed())) is None
    assert update.check("stable", 99, fetcher(feed())) is None


def test_dev_edition_reads_its_own_release():
    data = feed(channel="dev", asset="CrashLens-Dev.exe")
    info = update.check("dev", 1, lambda url: json.dumps(data).encode())
    assert info.url == "https://codestore.lt/download.php?channel=dev"
    assert update.feed_url("dev") == "https://codestore.lt/api/update.php?channel=dev"


@pytest.mark.parametrize(
    "bad",
    [
        {"channel": "dev"},  # another edition's update
        {"asset": "evil.exe"},
        {"sha256": "abc"},
        {"size": 0},
        {"size": 10**10},
        {"build": "x"},
        {"build": 0},
    ],
)
def test_odd_update_information_is_refused(bad):
    with pytest.raises(update.UpdateError):
        update.check("stable", 1, fetcher(feed(**bad)))


def test_unreadable_feed_is_refused():
    with pytest.raises(update.UpdateError):
        update.check("stable", 1, lambda url: b"<html>")
    with pytest.raises(update.UpdateError):
        update.parse(["not", "a", "dict"], "stable")


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/x",
        "https://evil.example/CrashLens.exe",
        "file:///C:/Windows/system32/cmd.exe",
        "https://github.com.evil.example/x",
    ],
)
def test_only_github_over_https(url):
    with pytest.raises(update.UpdateError):
        update._check_url(url)


def test_licence_key_goes_in_a_header_not_the_url(monkeypatch):
    seen = {}

    class Opener:
        def open(self, req, timeout):
            seen["url"], seen["key"] = req.full_url, req.get_header("X-license-key")
            raise update.urllib.error.URLError("offline")

    monkeypatch.setattr(update.urllib.request, "build_opener", lambda *a: Opener())
    update.set_license_key("CL-ABCD-EFGH-JKLM-NPQR")
    try:
        with pytest.raises(update.UpdateError):
            update.fetch_bytes(update.feed_url("stable"))
    finally:
        update.set_license_key("")
    assert seen["key"] == "CL-ABCD-EFGH-JKLM-NPQR" and "CL-" not in seen["url"]


def test_github_hosts_are_allowed():
    update._check_url("https://github.com/a/b/releases/download/latest/version.json")
    update._check_url("https://objects.githubusercontent.com/x")


def chunks_of(data, size=1000):
    def gen(url):
        for i in range(0, len(data), size):
            yield data[i : i + size]

    return gen


def test_download_verifies_and_reports_progress(tmp_path):
    info = update.parse(feed(), "stable")
    seen = []
    path = update.download(info, tmp_path, lambda d, t: seen.append((d, t)), chunks_of(EXE))
    assert path.name == "CrashLens.exe.new" and path.read_bytes() == EXE
    assert seen[-1] == (len(EXE), len(EXE))
    assert not (tmp_path / "CrashLens.exe.download").exists()


@pytest.mark.parametrize(
    "payload",
    [EXE[:-1] + b"y", EXE[:100], EXE + b"extra"],
    ids=["tampered", "cut-short", "too-big"],
)
def test_bad_download_is_thrown_away(tmp_path, payload):
    info = update.parse(feed(), "stable")
    with pytest.raises(update.UpdateError):
        update.download(info, tmp_path, None, chunks_of(payload))
    assert list(tmp_path.iterdir()) == []  # nothing left behind


def test_install_script_waits_swaps_with_backup_and_restarts(tmp_path):
    new = tmp_path / "it's new.exe.new"
    cur = tmp_path / "Crash'Lens.exe"
    script = update.install_script(4242, new, cur)
    assert "Wait-Process -Id 4242" in script
    assert "'" + str(cur).replace("'", "''") + "'" in script  # quotes escaped
    old = update._ps_quote(tmp_path / "Crash'Lens.exe.old")
    # current -> .old first, then new -> current
    assert script.index(f"-LiteralPath {update._ps_quote(cur)} -Destination {old}") < script.index(
        f"-LiteralPath {update._ps_quote(new)} -Destination {update._ps_quote(cur)}"
    )
    assert "Start-Process -FilePath" in script
    # the old exe is put back if the new one can't be moved in
    assert "catch { Move-Item -LiteralPath" in script


def test_start_install_runs_hidden_powershell_without_a_shell(tmp_path):
    calls = []
    argv = update.start_install(tmp_path / "a.new", tmp_path / "a.exe", pid=7, spawn=calls.append)
    assert calls == [argv]
    assert argv[0] == "powershell.exe" and "Hidden" in argv and "-EncodedCommand" in argv
    script = base64.b64decode(argv[-1]).decode("utf-16-le")
    assert "Wait-Process -Id 7" in script


def test_cleanup_removes_only_update_leftovers(tmp_path):
    exe = tmp_path / "CrashLens.exe"
    exe.write_bytes(b"current")
    (tmp_path / "CrashLens.exe.old").write_bytes(b"old")
    (tmp_path / "notes.txt").write_text("keep me")
    update.cleanup_old(exe)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["CrashLens.exe", "notes.txt"]


def test_folder_writable(tmp_path):
    assert update.folder_is_writable(tmp_path)
    assert not update.folder_is_writable(tmp_path / "missing")


def test_auto_update_setting_roundtrip(tmp_path):
    path = tmp_path / "s.json"
    Settings(auto_update=False).save(path)
    assert Settings.load(path).auto_update is False
    assert Settings().auto_update is True
