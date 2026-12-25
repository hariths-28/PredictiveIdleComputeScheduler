# Predictor and simulator: how to run them

Everything here so far ran on **generated laptops**. Those results test the code. They are not findings
and must not go into the paper as such. Every report and figure made from generated data says so itself.

## Set up once

```
pip install -r requirements/worker-env.txt -r requirements/dispatcher.txt -r requirements/research.txt
pip install -e . --no-deps
```

## With generated data

```
python -m idlegrid.oracle.explore --synthetic                                  # what the laptops did
python -m idlegrid.oracle.train --synthetic --ablations --leave-one-out        # train and test the predictor
python -m idlegrid.sim.run --config experiments/configs/sim_main.toml          # compare the policies
python -m idlegrid.sim.run --config experiments/configs/sim_sensitivity.toml   # change our settings
python -m idlegrid.sim.run --config experiments/configs/sim_ablation.toml      # change the predictor
```

Reports and figures go to `experiments/results/`. The full list of runs goes to `experiments/results/raw/`
and trained models to `data/models/`; git ignores both.

## With real data

1. **Collect.** Run the usage logger on every laptop. The predictor needs at least two weeks to train at
   all. The plan in the PRD is about six weeks for training and two for the simulation.
2. **Look first.** Copy the laptops' `~/.idlegrid/usage` folders into one folder, then run
   `python -m idlegrid.oracle.explore --input <folder>`. Check that `logged` is high and that the hours
   differ from each other. If they do not, there is no pattern to predict.
3. **Train.** `python -m idlegrid.oracle.train --input <folder>`. Leave out `--input` to read the project
   database instead (`IDLEGRID_DB_URL`).
4. **Go live**, if the report says "Accepted": `python -m idlegrid.oracle.registry activate <model id>`,
   then restart the dispatcher (or an admin calls `POST /api/v1/admin/oracle/reload`). Models that failed the test or learned from generated data are refused.
5. **Simulate.** In a copy of `sim_main.toml`, change `name`, set `source = "files"` and `path` (or
   `source = "database"`), list the `perf_scores` the agents measured, and set the days under `[period]`.
   With real tuning trials, replace `runtime_classes` by `runtime_median_sec` and `runtime_sigma`
   (`idlegrid.sim.workload.fit_lognormal` computes them).

## How it fits together

| Step | File | In one sentence |
|---|---|---|
| Usage samples to idle sessions | `oracle/availability.py` | A session is an unbroken time in which a job could run |
| Safe access to the past | `oracle/history.py` | `until(t)` can only return what was known at time t |
| Features | `oracle/features.py` | One function for training and for live use |
| Training examples | `oracle/dataset.py` | One example per minute of every session; split by date, never shuffled |
| Models | `oracle/models.py` | Baselines B1 and B2, production model M1, old random forest M2 |
| Training and testing | `oracle/train.py`, `oracle/evaluate.py` | Fit on old days, test on the newest |
| Live predictions | `oracle/oracle.py` | What the dispatcher calls every 30 s |
| Simulator | `sim/engine.py` | Jumps from event to event; uses the dispatcher's own policies |
| Study | `sim/run.py`, `sim/stats.py` | Every policy gets the same jobs on the same laptops, then a paired test |

## Where we differ from the PRD, and why

- **Seeds are averaged per time window before testing.** Five seeds in one window share the same laptop
  activity. Counting them as five observations would make p-values look better than they are.
- **Improvement is measured on averages**, not as a median of percentages per window. Many windows have no
  waste at all under the baseline, and a percentage of zero does not exist.
- **The simulator also asks the policy again every 30 s** while jobs wait. Otherwise a job that is waiting
  for a better laptop would never notice new predictions or the 15-minute starvation limit.
- **Results are CSV files**, not Parquet, so they open anywhere.
- The optional model M3 is not built.

## Simplifications in the simulator

- Starting a job and copying its files takes no time.
- A laptop whose owner returned is assumed to stay reachable, even if it was switched off later.
- Every laptop has 8 GB of free RAM, because the usage log records RAM only in percent.
