# Idle-time predictor: oracle-20261225-1427-synthetic

> **SYNTHETIC DATA.** These numbers come from generated laptops, not real ones. They show that the pipeline works. They say nothing about how well idle time can be predicted in reality, and must not be reported as findings.

Tested on 22,897 prediction points from 419 idle sessions that the model never saw. **Accepted** for live use by the PRD's rule.

## Predictors compared

Pinball loss is in seconds, lower is better. Coverage should be 0.9 for q10, 0.8 for q20 and 0.5 for q50.

| model | pinball_q10 | coverage_q10 | pinball_q20 | coverage_q20 | pinball_q50 | coverage_q50 | mae_q50_min |
|---|---|---|---|---|---|---|---|
| B1 | 278.157 | 0.898 | 521.444 | 0.798 | 1005.781 | 0.502 | 33.526 |
| B2 | 282.171 | 0.893 | 527.299 | 0.793 | 1017.475 | 0.501 | 33.916 |
| M1 | 275.025 | 0.901 | 510.822 | 0.802 | 957.972 | 0.505 | 31.932 |
| M2 | 493.004 | 0.627 | 626.268 | 0.627 | 1026.059 | 0.627 | 34.202 |
| M1-no-time | 276.304 | 0.899 | 515.757 | 0.797 | 993.204 | 0.482 | 33.107 |
| M1-no-current | 275.673 | 0.899 | 511.135 | 0.804 | 963.341 | 0.504 | 32.111 |
| M1-no-history | 276.269 | 0.901 | 516.075 | 0.804 | 964.157 | 0.501 | 32.139 |

B2 had its own numbers for 11% of the points and used B1 for the rest.

## If a job starts only when q20 covers it

Precision: of the jobs started, how many would have fitted. Recall: of the jobs that would have fitted, how many were started.

| job_minutes | precision | recall | share_started |
|---|---|---|---|
| 10 | 0.864 | 0.717 | 0.688 |
| 30 | 0.879 | 0.002 | 0.001 |
| 60 | nan | 0.000 | 0.000 |

## Where M1 does well and badly

| Laptop | points | mae_q50_min | coverage_q20 |
|---|---|---|---|
| node-1027c386bbc4 | 4388 | 35.355 | 0.819 |
| node-1e2f414c343c | 5090 | 31.589 | 0.814 |
| node-91b72265b1f5 | 4787 | 25.545 | 0.771 |
| node-c2ce7ed4d57b | 3673 | 27.783 | 0.793 |
| node-cd61d8f16adf | 4959 | 38.497 | 0.813 |

| System | points | mae_q50_min | coverage_q20 |
|---|---|---|---|
| Linux | 13151 | 31.782 | 0.810 |
| Windows | 4787 | 25.545 | 0.771 |
| macOS | 4959 | 38.497 | 0.813 |

| Local hour | points | mae_q50_min | coverage_q20 |
|---|---|---|---|
| 00-06 | 6396 | 44.761 | 0.819 |
| 06-12 | 6721 | 29.475 | 0.796 |
| 12-18 | 6770 | 26.967 | 0.818 |
| 18-24 | 3010 | 21.329 | 0.747 |

| Idle so far | points | mae_q50_min | coverage_q20 |
|---|---|---|---|
| 0-5 min | 2045 | 33.411 | 0.794 |
| 5-15 min | 3667 | 32.950 | 0.797 |
| 15-30 min | 4483 | 32.274 | 0.811 |
| 30-60 min | 5773 | 31.859 | 0.811 |
| 60-120 min | 5014 | 31.783 | 0.805 |
| 120+ min | 1915 | 28.217 | 0.769 |

## What M1 looks at

Extra q50 loss, in seconds, when a feature is shuffled. Around zero means it is not used.

| feature | loss_increase_sec |
|---|---|
| hour_sin | 70.5 |
| hour_cos | 28.4 |
| log_elapsed_idle | 5.7 |
| node_id | 3.2 |
| cpu_percent | 3.1 |
| log_mean_session_same_hour_7d | 3.0 |
| idle_frac_24h | 2.9 |
| hist_q50_remaining_given_elapsed | 2.0 |
| input_coarse | 2.0 |
| sessions_7d | 1.2 |
| dow_sin | 1.0 |
| idle_frac_1h | 0.9 |
| os_windows | 0.5 |
| is_weekend | 0.1 |
| os_darwin | 0.0 |
| battery_percent | 0.0 |
| host_cpu_percent | 0.0 |
| ram_percent | 0.0 |
| os_linux | -0.1 |
| on_ac | -1.3 |
| dow_cos | -1.7 |
| log_last_session_len | -4.4 |

## A laptop it has never seen

| left_out | M1_pinball_q20 | B1_pinball_q20 | M1_coverage_q20 | M1_mae_q50_min |
|---|---|---|---|---|
| node-1027c386bbc4 | 560.857 | 564.034 | 0.845 | 35.070 |
| node-1e2f414c343c | 514.476 | 532.703 | 0.821 | 31.879 |
| node-91b72265b1f5 | 420.154 | 428.294 | 0.760 | 26.458 |
| node-c2ce7ed4d57b | 444.347 | 446.880 | 0.754 | 29.400 |
| node-cd61d8f16adf | 604.238 | 619.753 | 0.815 | 38.184 |

## Calibration

![Promised against observed coverage](calibration.png)
