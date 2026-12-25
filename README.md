# IdleGrid: Predictive Idle-Compute Scheduler

IdleGrid borrows the team's **idle laptops** (Windows, macOS, Linux) to run ML jobs, **pauses a job within a second** when the laptop's owner comes back, and uses an **ML model trained on the team's own usage data** to send each job to the laptop most likely to stay free.

BACSE291 Innovative Design Project, SCOPE, VIT (2026–27). Team: Harith (dispatcher & integration), Arya (node agent), Amaan (database), Rejish (ML oracle & simulator), Ronit (executor, CLI, dashboard & HPO).

## Docs
- [`docs/PRD.md`](docs/PRD.md): the full plan, member sections and binding contracts
- [`docs/contract.md`](docs/contract.md): the shared data contract in plain words
- [`docs/LLM_BUILD_PROMPT.md`](docs/LLM_BUILD_PROMPT.md): prompts for building each phase with an AI assistant
- [`docs/runbook/coordinator.md`](docs/runbook/coordinator.md): run the grid, share a laptop, give the demo
- [`docs/runbook/agent_os_checklist.md`](docs/runbook/agent_os_checklist.md): what must still be checked on real laptops
- [`docs/runbook/database.md`](docs/runbook/database.md): MySQL setup and migrations
- [`docs/runbook/network.md`](docs/runbook/network.md): network test and Tailscale setup

## Layout
```
idlegrid/
  common/      shared contract (models.py) + paths      [Harith]
  agent/       node agent on every laptop                [Arya]
  dispatcher/  coordinator: API, scheduler, policies     [Harith]
  db/          MySQL engine, migrations, queries         [Amaan]
  oracle/      idle-time prediction                      [Rejish]
  executor/    runs jobs, pause/resume                   [Ronit]
  packager/    job and result bundles                    [Ronit]
  cli/         gridctl command-line tool                 [Ronit]
  dashboard/   web dashboard (templates + static)        [Ronit]
  hpo/         parameter tuning over many laptops        [Ronit]
  devtools/    simulated laptops for development         [Harith]
examples/      demo jobs, and a tuning example in hpo/
tests/         unit/, integration/ (needs MySQL) and e2e/ (browser)
scripts/       network probe, secret check
```

## Quick start (Python 3.12 and MySQL 8)
```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements/worker-env.txt -r requirements/dispatcher.txt -r requirements/dev.txt
pip install -e . --no-deps

export IDLEGRID_DB_URL='mysql+pymysql://idlegrid:<password>@127.0.0.1:3306/idlegrid'   # see docs/runbook/database.md
python -m idlegrid.db.migrate
python -m idlegrid.db.admin create-user --name Harith --admin   # prints your token once
idlegrid-dispatcher --sim-nodes 4                               # try everything on one computer
```
Open http://127.0.0.1:8000, log in with the token, start a job, and press **Owner comes back** on the laptop that runs it.

The same from the command line:
```bash
gridctl login --url http://127.0.0.1:8000 --token <token>
gridctl nodes
gridctl submit examples/jobs/monte_carlo_pi.py --follow
gridctl hpo create examples/hpo/objective.py --space examples/hpo/space.json --n-trials 20 --parallel 4
gridctl demo-run                     # pause and resume on this computer, without a coordinator
```
Real laptops join with `idlegrid-agent connect` and `idlegrid-agent run`: see [`docs/runbook/coordinator.md`](docs/runbook/coordinator.md).

## Log laptop usage without the grid
```bash
idlegrid-agent idle-test                 # does it notice when you touch the keyboard?
idlegrid-agent log-only                  # one row every 15 s, no server needed
bash scripts/install_autostart_unix.sh   # start at login (Windows: scripts\install_autostart_windows.bat)
```
Rows go to `~/.idlegrid/usage/YYYY-MM-DD.csv`, and are sent to the coordinator once the laptop joins. On Linux this needs GNOME, or an X11 session with `xprintidle` installed.

## Tests
```bash
pytest tests/unit -m "not mysql"                                  # no MySQL needed
IDLEGRID_DB_URL=<url of an empty test database> pytest            # everything; the user must be allowed to create databases
pip install playwright && playwright install chromium             # once, for the browser test
```

## Predictor and simulator
Training, testing and simulating, with generated or real data: [`experiments/README.md`](experiments/README.md).

## Contributing
Feature branch → pull request → CI green (lint + tests on Windows, macOS, Linux) → one teammate's review. Contract changes follow [`docs/contract.md`](docs/contract.md). Never commit secrets: credentials come from `IDLEGRID_*` environment variables.
