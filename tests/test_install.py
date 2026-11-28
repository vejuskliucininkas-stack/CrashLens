"""One copy of CrashLens, in one place."""

from __future__ import annotations

import base64

import pytest

from crashlens import install

EXE = b"MZ" + b"\0" * (install.MIN_EXE_BYTES + 10)


@pytest.fixture
def appdata(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    return tmp_path


def exe(path, data=EXE):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_install_folders_per_edition(appdata):
    assert install.installed_exe("stable") == appdata / "Local/Programs/CrashLens/CrashLens.exe"
    assert (
        install.installed_exe("dev") == appdata / "Local/Programs/CrashLens Dev/CrashLens-Dev.exe"
    )
    assert install.install_dir("source") is None


def test_source_copy_never_installs(appdata):
    assert install.decide(None, "stable", 5) == "none"
    assert install.decide(appdata / "x.exe", "source", 5) == "none"


def test_first_start_installs_then_installed_copy_does_nothing(appdata):
    downloaded = exe(appdata / "Downloads/CrashLens.exe")
    assert install.decide(downloaded, "stable", 20) == "install"
    calls = []
    target = install.install(downloaded, "stable", 20, run=calls.append)
    assert target.read_bytes() == EXE and install.installed_build("stable") == 20
    assert install.decide(target, "stable", 20) == "none"
    script = base64.b64decode(calls[0][-1]).decode("utf-16-le")
    assert "CreateShortcut" in script and "'Programs'" in script and "'Desktop'" in script


def test_old_copy_hands_over_to_newer_installed_one(appdata):
    install.install(exe(appdata / "Downloads/CrashLens.exe"), "stable", 25, run=lambda a: None)
    old = exe(appdata / "Desktop/CrashLens.exe")
    assert install.decide(old, "stable", 18) == "handover"  # build 18 < installed 25
    assert install.decide(old, "stable", 25) == "handover"  # same build: use installed
    assert install.decide(old, "stable", 30) == "install"  # newer download replaces it


def test_only_crashlens_exe_files_are_ever_removed(appdata):
    good = exe(appdata / "Downloads/CrashLens (2).exe")
    dev = exe(appdata / "Desktop/CrashLens-Dev.exe")
    other = exe(appdata / "Downloads/Setup.exe")
    small = exe(appdata / "Downloads/CrashLens.exe", b"MZ tiny")
    fake = exe(appdata / "Downloads/crashlens-dev.exe", b"PK" + EXE[2:])
    assert install.is_own_old_copy(good) and install.is_own_old_copy(dev, "dev")
    for path in (other, small, fake):
        assert not install.is_own_old_copy(path)
    assert install.remove_old_copy(good, attempts=1)
    assert not good.exists()
    assert not install.remove_old_copy(other, attempts=1) and other.exists()


def test_installed_copy_is_never_removed(appdata):
    target = install.install(exe(appdata / "d/CrashLens.exe"), "stable", 3, run=lambda a: None)
    assert not install.is_own_old_copy(target)
    assert not install.remove_old_copy(target, attempts=1)
    assert target.exists()


def test_install_failure_is_explained(appdata, monkeypatch):
    def locked(*_a, **_k):
        raise PermissionError("in use")

    monkeypatch.setattr(install.shutil, "copy2", locked)
    with pytest.raises(install.InstallError, match="close it"):
        install.install(exe(appdata / "d/CrashLens.exe"), "stable", 3, run=lambda a: None)


def test_shortcut_script_quotes_paths(tmp_path):
    script = install.shortcut_script(tmp_path / "it's" / "CrashLens.exe", "CrashLens")
    assert "it''s" in script and "'CrashLens.lnk'" in script


def test_launch_passes_where_it_came_from(tmp_path):
    calls = []
    install.launch(tmp_path / "a.exe", "--installed-from", "x", spawn=calls.append)
    assert calls == [[str(tmp_path / "a.exe"), "--installed-from", "x"]]
