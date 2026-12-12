# AGENTS.md: ha-monolith-htp1

This project follows agentic SDLC v3.0 (`ajguerre1/agentic-sdlc`, `AGENTIC_SDLC.md`). That guide decides anything this file doesn't cover. Where this file is more specific, this file wins.

## Project

- **What it is:** a Home Assistant custom integration for the Monoprice Monolith HTP-1 AV processor, over the unit's WebSocket interface, installed through HACS. Domain `ha_monolith_htp1`, package `custom_components/ha_monolith_htp1/`, with its client vendored in `htp1/`. What users see is in `README.md`.
- **Stack:** Python 3.13; Home Assistant 2026.8.0 or later; ruff; pytest with `pytest-asyncio`, and `pytest-homeassistant-custom-component` for `tests/ha/`; hassfest and the HACS action in CI.
- **Modules:** E (releases, `docs/agentic-sdlc/RELEASES.md`) and P (public repo).
- **Live systems:** none from this repo. Once installed, the integration controls the processors: power, volume, inputs, sound modes, and settings such as lip sync and the Dirac slot. Tests use the fakes in `tests/fakes.py` and the fake device `tools/fake_htp1.py`.

## Checks (run before every PR; CI's `gate` runs the same)

```text
pip install --upgrade ruff pytest pytest-asyncio pytest-socket aiohttp websockets
ruff check .
ruff format --check .
pytest tests/ --ignore=tests/ha
```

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
- Act on a live system (guide §7). Write to a processor only as the first two notes below allow; reading one is passive.
- Read, print or commit credentials.
- Get around a refusal. Say what was refused, and ask.

## Project notes

- **Five live processors, in an occupied home.** A stray volume, power or input command is heard in someone's room at once. Only the one lab unit may take writes, and only after asking Alvaro; which unit it is, and its address, are in the gitignored `local/lab-unit.md`. Every other unit is read-only: connect, send `getmso`, watch `msoupdate`, disconnect. The unit serves concurrent connections without fighting its web UI.
- **One write class per run.** Ask before each new class (volume, power, input, Dirac slot, lip sync), write one path per run, and record a `getmso` before and after. Never send `/powerAction: "reboot"`.
- **`"off"` is a shutdown.** `/powerAction: "off"` takes the network down with the unit, which then has to be started from its front panel. `turn_off` defaults to `"sleep"`, which keeps the network; shutdown has its own button, disabled by default.
- **About 50 wall panels** get every state change from the live Home Assistant. Write entity state only when what it reports has changed: a chatty integration is a regression.
- **No runtime dependencies.** `manifest.json` keeps `requirements: []`: aiohttp comes with Home Assistant, and `websockets` is for the fake device only. Never a `git+https` requirement, which Home Assistant refetches on every restart.
- **The device.** `ws://<host>/ws/controller` on port 80; no auth, no TLS, no REST API. Firmware 2.1.2 and later advertise `_htp1._tcp.local.` over mDNS (the manifest's `zeroconf`); older firmware advertises nothing, so manual setup stays. Frames are `verb JSON`, split on the first space only. `getmso` returns the `mso` document, `changemso` writes RFC 6902 `replace` ops, and the unit pushes `msoupdate` on every change from any source. Junk gets `error "bad-verb"`, and the connection survives. More in `docs/htp1-device-notes.md` and `docs/design/`.
- **Invariants from real defects** in an earlier driver for this processor. Never simplify one away:
  1. a 15 s connect and handshake timeout: after a reboot the unit accepts TCP before `/ws/controller` is live;
  2. an "already there" guard before every write (a held volume ramp once rewrote the same dB ~600 times);
  3. round half down (`ceil(x - 0.5)`), never `round()`, so volume lands quieter than asked, never louder;
  4. a write queue with a 50 ms debounce, coalesced by path into one `changemso`: never an empty op array, `replace` only;
  5. a parse-failure budget of 3, reset only on a deliberate re-request, never in the error path's own retry;
  6. the write queue is discarded on disconnect, because replaying it applies a stale command minutes later;
  7. a per-client `random.Random(seed)` for backoff jitter, never `random.seed()`, which changes it for all of Home Assistant;
  8. absence tolerance: a missing path disables the feature that needs it instead of raising an error.
- **The fake device** is `tools/fake_htp1.py`: the real protocol over an invented document, with fault injection. `accept-tcp-no-upgrade` is the only way to prove the 15 s timeout fires.
- **Public repo, no site data.** No real addresses, hostnames, serial numbers, unit names, input labels, Dirac slot names, room or occupant names in code, tests, docs, commit messages or issues. Docs use labelled placeholders (`192.168.1.50`, a placeholder); tests use `10.0.0.1` and `127.0.0.1`. A real `mso` document is site data: scrub it before it becomes a fixture. Real values go in the gitignored `local/`, raw captures in `scripts/output/`. The HTP-1 has no credentials; what needs protecting is the topology.
- **Python 3.13.** `pyproject.toml` targets `py313`, and CI runs 3.13.
- **The weekly run can stop.** GitHub turns off a public repo's scheduled workflows after 60 days without activity, as it did to the old `validate.yml` in November 2026. When `weekly.yml` shows as disabled, turn it back on with `gh workflow enable weekly.yml`.
- **Home Assistant access**, when a task needs it, goes through the machine-wide store, as Alvaro's global `CLAUDE.md` says: load it, never read it.
