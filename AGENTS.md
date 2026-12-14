# AGENTS.md: ha-monolith-htp1

This project follows agentic SDLC v3.0 (`ajguerre1/agentic-sdlc`, `AGENTIC_SDLC.md`). That guide decides anything this file doesn't cover. Where this file is more specific, this file wins.

## Project

- **What it is:** a Home Assistant custom integration for the Monoprice Monolith HTP-1 AV processor, over the unit's WebSocket interface, installed through HACS. Domain `ha_monolith_htp1`, package `custom_components/ha_monolith_htp1/`, with its client vendored in `htp1/`. What users see is in `README.md`.
- **Stack:** Python 3.14 in CI (ruff targets `py313`); Home Assistant 2026.8.0 or later; ruff; pytest with `pytest-asyncio`, and `pytest-homeassistant-custom-component` for `tests/ha/`; hassfest and the HACS action in CI.
- **Modules:** E (releases, `docs/agentic-sdlc/RELEASES.md`) and P (public repo).
- **Live systems:** five HTP-1 processors in an occupied home, each reached over the LAN at its WebSocket (guide §7). Agents may read any of them: connect, send `getmso`, watch `msoupdate`, disconnect; the unit serves concurrent connections without fighting its web UI. About 50 wall panels follow their state through the live Home Assistant, so nothing, the integration included, writes state that hasn't changed: a chatty integration is a regression. Writes go only to the lab unit, and only after Alvaro says yes to that write in the session; then put back what you found. Never send `/powerAction: "reboot"`. `"off"` is a shutdown that takes the unit off the network; the integration's default off is `"sleep"`. Once installed, the integration controls power, volume, inputs, sound modes, lip sync and the Dirac slot. Tests use the fakes in `tests/fakes.py` and the fake device `tools/fake_htp1.py`.

## Checks (run before every PR; CI's `gate` runs the same)

```text
pip install --upgrade ruff pytest pytest-asyncio pytest-socket aiohttp websockets
ruff check .
ruff format --check .
python -P -m pytest -c pyproject.toml --import-mode=importlib -p no:cacheprovider tests/test_fixtures.py -v
python -P -m pytest -c pyproject.toml --import-mode=importlib -p no:cacheprovider tests/test_probe.py -v
pytest tests/ --ignore=tests/ha
```

The guards run first, each alone, in a process of its own (guide §3): every file that process loads is critical. `-P` and `--import-mode=importlib` keep the checkout's root and the test folders off the front of `sys.path`, and `tests/conftest.py` appends the folders it adds instead of putting them first, so a new file in one of them, such as a `pdb.py`, can't load itself into a guard's process in place of the real module. `-c pyproject.toml` keeps a config file elsewhere, such as `tests/pytest.ini`, from replacing the project's. CI also runs `tests/ha/test_diagnostics.py` that way, before the full suite.

`tests/ha/` imports Home Assistant, which can't be imported on Windows (`homeassistant.runner` imports the POSIX-only `fcntl`), so it runs in CI only (`pip install -r requirements-test.txt`, then `pytest tests/`). CI also checks that `strings.json` and `translations/en.json` are identical, and runs hassfest and HACS validation. CI installs the latest ruff, so upgrade yours before trusting a local run.

## Lanes

- **Critical** paths are the ones in `.github/CODEOWNERS`: GitHub waits for Alvaro's approval before merging.
- **Routine** is everything else: it merges when CI passes.
- **The agent rule.** Code that acts on a live system, moves money, handles credentials, deletes data or deploys goes under a critical path. Otherwise, add its path to CODEOWNERS in the same PR.

This project's critical paths:
- `htp1/` (client, protocol, the writable paths in `mso.py`, options), `coordinator.py`, `media_player.py`, `number.py`, `select.py`, `switch.py` and `button.py`: they send commands to the processors. New code that writes to a unit goes there too.
- `const.py`, `config_flow.py` and `__init__.py`: what "off" means, the volume ceiling, which address an entry writes to, and the client's `allow_writes`.
- `scripts/`: `probe_htp1.py` connects to a real unit. It stays read-only, and `tests/test_probe.py` checks that.
- `manifest.json` and `hacs.json`: they set the integration's dependencies, its version, and the Home Assistant version it needs.
- `diagnostics.py`, `strings.json` and `translations/en.json`: diagnostics' `TO_REDACT` keeps a home's layout out of public issues, and the strings tell sleep from shutdown (a swap made in both files still passes the strings diff).
- `.gitignore` and `tests/test_fixtures.py`: they keep `local/`, `scripts/output/` and real captures out of a public history. `tests/test_probe.py` keeps the probe read-only and quiet about the house; `tests/ha/test_diagnostics.py` keeps the redaction honest.
- What those three guards' processes load: `tests/support.py` (every guard), `entity.py` and `sensor.py` (the diagnostics test sets up the whole integration), and `tests/fixtures/mso_modern.json`, where the probe and diagnostics tests get the strings they look for.

## Workflow (guide §4)

1. Use one branch and one Orca worktree per task.
2. Write the code and its tests, then run the checks above.
3. Open the PR, using Conventional Commits, with `Closes #n`, the lane and the check output.
4. Run one fix round: fix or answer every review thread, and resolve it. Anything for later becomes an issue labelled `follow-up`.
5. Run `gh pr merge --auto --squash`. If `main` moves on, run `gh pr update-branch`.
6. Clean up once the PR is merged or closed: the branch, the worktree and the scratch (guide §5).

## Never

- Merge by hand, approve a PR, or use admin bypass.
- Force-push, rewrite published history, or delete `main`, `state` or a tag.
- Create a release tag or deploy, except through the release gate with a code Alvaro has just given.
- Act on a live system (guide §7). The processors are the exception **Live systems** sets out: read any of them; write only to the lab unit, after Alvaro's yes for that write in the session, and put back what you found; never `reboot`.
- Read, print or commit credentials.
- Get around a refusal. Say what was refused, and ask.

## Project notes

- **The lab unit** is the only processor that takes writes. Which one it is, and its address, are in the gitignored `local/lab-unit.md`. A stray volume, power or input command to any other is heard in someone's room at once.
- **One write class per run.** Each write still needs Alvaro's yes (**Live systems**). Write one path per run, of one class (volume, power, input, Dirac slot, lip sync), and record a `getmso` before and after. A script that writes to a real unit puts the value back in a `finally`, and must not be able to die of its own logging first: one raised `UnicodeEncodeError` from a `print` between the write and the restore, and left a unit holding the new value.
- **`"off"` is a shutdown.** `/powerAction: "off"` takes the network down with the unit, which then has to be started from its front panel. `turn_off` defaults to `"sleep"`, which keeps the network; shutdown has its own button, disabled by default.
- **No runtime dependencies.** `manifest.json` keeps `requirements: []`: aiohttp comes with Home Assistant, and `websockets` is for the fake device only. Never a `git+https` requirement, which Home Assistant refetches on every restart.
- **The device.** `ws://<host>/ws/controller` on port 80; no auth, no TLS, no REST API. Firmware 2.1.2 and later advertise `_htp1._tcp.local.` over mDNS (the manifest's `zeroconf`); older firmware advertises nothing, so manual setup stays. Frames are `verb JSON`, split on the first space only. `getmso` returns the `mso` document, `changemso` writes RFC 6902 `replace` ops, and the unit pushes `msoupdate` on every change from any source, sometimes as one unwrapped op instead of an array. Newer firmware sometimes sends JSON with no verb at all, an update or a whole document. Junk gets `error "bad-verb"`, and the connection survives. More in `docs/htp1-device-notes.md` and `docs/design/`.
- **Invariants from real defects** in an earlier driver for this processor. Never simplify one away:
  1. a 15 s connect and handshake timeout: after a reboot the unit accepts TCP before `/ws/controller` is live;
  2. an "already there" guard before every write (a held volume ramp once rewrote the same dB ~600 times);
  3. round half down (`ceil(x - 0.5)`), never `round()`, so volume lands quieter than asked, never louder;
  4. a write queue flushed 50 ms after the first queued write: a fixed window, not a debounce, since later writes join it without moving it. Writes are coalesced by path, the last value winning, into one `changemso` of `replace` ops, never an empty op array;
  5. a parse-failure budget of 3 consecutive failures. Below it the client re-requests the document; at it, it logs once and stops re-requesting (during setup, it raises). The count resets on each connect, on the first document, on any message in the read loop that isn't malformed, and on a deliberate refresh (`async_refresh`, which the reconcile watchdog also calls), never in the error path's own retry;
  6. the write queue is discarded on disconnect, because replaying it applies a stale command minutes later;
  7. a per-client `random.Random(seed)` for backoff jitter, never `random.seed()`, which changes it for all of Home Assistant;
  8. absence tolerance: a missing path disables the feature that needs it instead of raising an error.
- **The fake device** is `tools/fake_htp1.py`: the real protocol over an invented document, with fault injection. `accept-tcp-no-upgrade` is the only way to prove the 15 s timeout fires.
- **Public repo, no site data.** No real addresses, hostnames, serial numbers, unit names, input labels, Dirac slot names, room or occupant names in code, tests, docs, commit messages or issues. Docs use labelled placeholders (`192.168.1.50`, a placeholder); tests use `10.0.0.1` and `127.0.0.1`. A real `mso` document is site data: scrub it before it becomes a fixture. Real values go in the gitignored `local/`, raw captures in `scripts/output/`. The HTP-1 has no credentials; what needs protecting is the topology.
- **IDs.** Acceptance criteria are `AC-nn` rows in a requirements doc's table, each naming the tests that prove it. Tests cite AC IDs and backlog IDs (`HW-06`) in their docstrings. `tests/test_traceability.py` reads the table in every requirements doc under `docs/requirements/`. It fails when a row names no test, or a test that doesn't exist, when it can't read an `AC-nn` row, or when a known table shrinks below its floor, so a renamed or split test is renamed in its row too. Backlog IDs in `docs/planning/backlog.md` are never reused, and an item closes only with evidence (a test name, a CI run or a live observation).
- **Python 3.14 in CI.** Home Assistant 2026.3 and later need Python 3.14.2, and `hacs.json` asks for 2026.8.0. On 3.13, pip quietly resolved Home Assistant 2026.2.3, so `tests/ha/` ran against a version this integration doesn't support. `requirements-test.txt` floors `pytest-homeassistant-custom-component` at 0.13.363 (Home Assistant 2026.9.0); a floor, so the weekly run meets new releases. `pyproject.toml` still targets `py313`.
- **The weekly run can stop.** GitHub turns off a public repo's scheduled workflows after 60 days without activity, as it did to the old `validate.yml` in November 2026. When `weekly.yml` shows as disabled, turn it back on with `gh workflow enable weekly.yml`.
- **Home Assistant access**, when a task needs it, goes through the machine-wide store, as Alvaro's global `CLAUDE.md` says: load it, never read it.
