# IdleGrid: Predictive Idle-Compute Scheduler

IdleGrid borrows the team's **idle laptops** (Windows, macOS, Linux) to run ML jobs, **pauses a job within a second** when the laptop's owner comes back, and uses an **ML model trained on the team's own usage data** to send each job to the laptop most likely to stay free.

BACSE291 Innovative Design Project, SCOPE, VIT (2026–27). Team: Harith (dispatcher & integration), Arya (node agent), Amaan (database), Rejish (ML oracle & simulator), Ronit (executor, CLI, dashboard & HPO).

## Docs
- [`docs/PRD.md`](docs/PRD.md): the full plan, member sections and binding contracts
- [`docs/contract.md`](docs/contract.md): the shared data contract in plain words
- [`docs/LLM_BUILD_PROMPT.md`](docs/LLM_BUILD_PROMPT.md): prompts for building each phase with an AI assistant
- [`docs/runbook/database.md`](docs/runbook/database.md): MySQL setup and migrations
- [`docs/runbook/network.md`](docs/runbook/network.md): network test and Tailscale setup

## Layout
```
idlegrid/
  common/      shared contract (models.py) + paths      [Harith]
  agent/       node agent on every laptop                [Arya]
  dispatcher/  coordinator server (prototype: app + mock cluster)  [Harith]
  db/          MySQL engine, migrations (old prototype in db/legacy)  [Amaan]
  oracle/      idle-time prediction                      [Rejish]
  executor/    runs jobs, pause/resume                   [Ronit]
  packager/    job and result bundles                    [Ronit]
  cli/         gridctl command-line tool                 [Ronit]
  dashboard/   web dashboard (templates + static)        [Ronit]
examples/jobs/ demo workloads
tests/         unit/ and integration/
scripts/       network probe, secret check
```

## Quick start (Python 3.12)
```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements/worker-env.txt -r requirements/dispatcher.txt -r requirements/dev.txt
pip install -e . --no-deps

pytest                                   # all tests
idlegrid-dispatcher --host 0.0.0.0       # coordinator + dashboard on http://<this-laptop>:8000
idlegrid-agent --dispatcher http://<coordinator>:8000/api/v1/heartbeat   # on each laptop
gridctl cluster                          # laptops as the coordinator sees them
gridctl demo-run --type pi               # local pause/resume demo
```

## Review 1 demo: real laptops on the dashboard
1. Coordinator laptop: `idlegrid-dispatcher --host 0.0.0.0` (add `--no-sim` to hide the four simulated laptops).
2. Every other laptop: `idlegrid-agent --dispatcher http://<coordinator-ip>:8000/api/v1/heartbeat --interval 2`.
3. Open `http://<coordinator-ip>:8000`. Each real laptop shows up as a **Live laptop** card: HOST ACTIVE while its owner is using it, IDLE (RISKY) when idle, OFFLINE 15 s after its agent stops.

Real laptops are never given jobs yet. That needs the idle predictor (Phase 3) and the real scheduler (Phase 1–2). Jobs still run on the simulated laptops.

## Log laptop usage (all five laptops)
```bash
idlegrid-agent log-only                  # one row every 15 s, no server needed
bash scripts/install_autostart_unix.sh   # start at login (Windows: scripts\install_autostart_windows.bat)
```
Rows go to `~/.idlegrid/usage/YYYY-MM-DD.csv`. Check that `user_inactivity_sec` is filled in: if it is empty, activity can't be read on that laptop. Linux needs an X11 session with `xprintidle` installed (Wayland is not supported yet).

## Predictor and simulator
Training, testing and simulating, with generated or real data: [`experiments/README.md`](experiments/README.md).

## Contributing
Feature branch → pull request → CI green (lint + tests on Windows, macOS, Linux) → one teammate's review. Contract changes follow [`docs/contract.md`](docs/contract.md). Never commit secrets: credentials come from `IDLEGRID_*` environment variables.
