# CrashLens

**Find out why your Windows 11 PC crashes, freezes or misbehaves - in plain language.**

CrashLens reads what Windows already records (the event log, crash dumps, device
and disk status), explains what it means, and suggests fixes. Repairs only run
after you approve each one, and scanning never changes anything.

> **Status: 0.1.0 - early version.** Developed and tested with recorded data; it has
> not yet been verified on a real Windows 11 PC. See [docs/STATUS.md](docs/STATUS.md).

## What it does

**Crash & blue screen analysis**
- Blue screens (BSODs) from the last 1-365 days, grouped by stop code, with a
  plain-language explanation, likely causes and next steps for 35+ stop codes
- Combines three sources so nothing is counted twice: BugCheck events, Kernel-Power 41
  and crash dump files (`C:\Windows\Minidump`)
- Unexpected restarts without a blue screen (power loss, freezes, forced power-off)
- Graphics driver resets, hardware (WHEA) errors
- Program crashes and freezes, grouped by program and faulting module, with hints
  ("the crash was inside the NVIDIA graphics driver")
- **What changed just before the crashes started**: driver installs, Windows
  updates and program installs in the 7 days before the first crash
- Windows updates that keep failing, with their error codes
- Windows' own reliability index

**System health scan**
- Free space on every drive; disk health, SSD wear and temperature
- Disk and file-system errors in the event log
- Devices with driver problems (Device Manager error codes, explained)
- Pending restarts, uptime, memory pressure
- How long since the last Windows update
- Whether virus protection is on and current (read-only)
- Number of startup programs

**Fix everything - always with your approval**
- One "Fix everything" button runs every fix that applies (making a restore point
  first), with a single Windows permission prompt, then checks again
- System File Checker, DISM check/scan/repair, read-only drive scan (`chkdsk /scan`),
  create a restore point, Windows Memory Diagnostic
- Shortcuts to Device Manager, Windows Update, Windows Security, Reliability Monitor,
  Startup apps and Storage settings
- Each repair shows exactly what will happen and the exact command; the Run button
  stays disabled until you confirm. Results are explained in plain language, and
  every repair is recorded in a history log.
- No repair deletes files, changes security settings or turns off protection.

**Made for everyone**
- One big "Check my computer" button; results in plain words ("Your computer crashed
  with a blue screen 3 times") with a "Fix it" button and "Tell me more"
- Only the problems that matter are shown first; small things are folded away
- Welcome screen on first start
- Settings: light / dark / same as Windows, three text sizes, how far back to look
- Technical details and an expert Details page are one switch away

**Reports to share**
- Save as a web page (HTML), Markdown (for forums) or JSON
- Personal details (user name, computer name, e-mails, serial numbers, profile paths)
  are removed by default

## Start it on Windows 11

1. Download **CrashLens.exe** from the
   [Releases page](https://github.com/vejuskliucininkas-stack/CrashLens/releases/latest).
2. Double-click it. That's all - nothing to install.

The first time, Windows may show a blue box "Windows protected your PC" (the app
is not code-signed yet): click **More info**, then **Run anyway**.

CrashLens updates itself: when a new version is published it shows
"A new version is ready - Update now", downloads it from GitHub, checks it is
genuine (SHA-256) and restarts. Nothing is installed without that click.

## Reviews and problem reports

In **Settings -> Feedback**, anyone can press **Report a problem** or **Leave a
review** (1-5 stars). Problem reports can include the PC's technical details, with
the person's name and computer name removed. Nothing is sent until they press Send;
if the PC is offline the message waits and is sent automatically next time.

Messages go to the owner's Google Form ("CrashLens feedback") and land in the
private Google Sheet "CrashLens feedback (Atsakymai)". The **Dev** edition has a
**See reports from people** button in Settings that opens them. The form's
address is in `src/crashlens/feedback_config.py` (a form address is meant to be
public: it only lets people fill the form in). Tests never send real reports.

## Selling CrashLens (codestore.lt)

- **Free trial:** the public CrashLens.exe runs with every feature for 7 days
  (counted per PC on codestore.lt, so reinstalling doesn't restart it).
- **Full version, 3,99 € once:** "Buy" on codestore.lt opens Stripe Checkout. The
  thank-you page and an email give a licence key (works on up to 3 PCs). Entering
  it in the trial app makes it the full version - nothing new to download.
- **Lost key:** codestore.lt/recover.php emails it again. Refunds switch the key off.
- **Owner tools** (owner licence key): in the Dev app's Developer page, and on the
  phone at **codestore.lt/admin** (add it to the home screen): sales, trials, give
  free licences, switch licences off/on, publish an update to everyone.
- **Server:** `server/public` (PHP) is deployed to Hostinger with the site. Secrets
  (Stripe keys, GitHub tokens, owner keys) live only in
  `codestore-private/config.php` on the server, outside public_html. Tests:
  `pytest server/tests` (real PHP, pretend Stripe).

## Two editions: Dev and public

| | **CrashLens Dev** (for testing) | **CrashLens** (for everyone) |
|---|---|---|
| File | `CrashLens-Dev.exe` | `CrashLens.exe` |
| Download | [dev release](https://github.com/vejuskliucininkas-stack/CrashLens/releases/tag/dev) | [latest release](https://github.com/vejuskliucininkas-stack/CrashLens/releases/latest) |
| Gets a new version | every time the code changes | only when the owner publishes it |
| Looks like | orange buttons, orange **DEV** strip on top, DEV icon, extra **Developer** page | the normal blue app |
| Updates | installs every new build by itself (checks at start and every 15 min) | asks "Update now?" first |
| Settings folder | `%LOCALAPPDATA%\CrashLens Dev` | `%LOCALAPPDATA%\CrashLens` |

Installing: the first time either edition is opened it puts itself in
`%LOCALAPPDATA%\Programs\CrashLens` (or `CrashLens Dev`), adds Start menu and
Desktop shortcuts, and removes the downloaded file, so there is only ever one copy.
Opening an older downloaded copy just starts the installed (newer) one and removes
the old file. The public edition asks before installing; the Dev edition doesn't.

How a change reaches people:

1. A change is pushed to `main`. GitHub builds both editions from the same code,
   self-tests them on Windows, and publishes **CrashLens Dev** (release `dev`).
2. Your Dev app says "A new version is ready" -> **Update now**. Test it.
3. Happy with it? On GitHub open **Actions -> Publish to everyone -> Run workflow**
   (works in the GitHub phone app too). You can type "What's new" for people to see.
4. That copies the public CrashLens.exe built from exactly the code you tested to
   the `latest` release, and every CrashLens app offers the update.

Publishing refuses to run when there is nothing newer than what everyone already
has, or when the file doesn't match its checksum. Each published version is also
kept as its own release (`v0.3.0-build57`, ...) for the history.

Note: apps download updates from the public Releases page, so the repository (or
at least its releases) must be public for updates to work.

Without the .exe, you can also download the source and double-click
**CrashLens.bat**, which sets everything up by itself.

### Manual setup (optional)

```
py -m venv .venv
.venv\Scripts\activate
pip install -e ".[gui]"
crashlens            # the app
crashlens --demo     # the app with sample data
```

### Command line

```
crashlens scan                      # print all findings
crashlens scan --days 90 --json     # JSON, personal details removed
crashlens report report.html        # save a shareable report (.html / .md / .json)
crashlens repairs                   # list repairs
crashlens repair sfc_scan           # explains the repair, then asks you to type RUN
crashlens repair dism_restore --dry-run
crashlens audit                     # repair history
```

### Build a standalone .exe

```
pip install -e ".[gui,build]"
python packaging\build.py                          # CrashLens.exe + crashlens-cli.exe
python packaging\build.py --editions stable,dev --build 42 --commit <sha>
```
This creates `dist\CrashLens.exe`, `dist\CrashLens-Dev.exe` and
`dist\crashlens-cli.exe`, plus `dist\version-*.json` (the update information)
when `--build` is given. Icons are drawn from the logo code by
`packaging\make_icons.py`.

## For developers

```
pip install -e ".[dev]"
pytest                    # 127 tests; GUI tests run headless
ruff check src tests      # lint
python scripts/secret_scan.py
```
Everything except live Windows queries can be developed on any OS using demo mode
and `FakeRunner`. On Windows, `pytest` additionally runs `tests/test_windows_live.py`,
which runs every check against the real system (read-only).

- Architecture: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- Security design: [docs/SECURITY.md](docs/SECURITY.md)
- Features done / known problems: [docs/STATUS.md](docs/STATUS.md)
- ChatGPT review workflow: [review/README.md](review/README.md)
- Task queue: [review/TASKS.md](review/TASKS.md)

## Where CrashLens keeps its files

`%LOCALAPPDATA%\CrashLens\audit.log` - the repair history. CrashLens writes nothing
else unless you save a report.
