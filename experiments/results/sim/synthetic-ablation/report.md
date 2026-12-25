# Simulation: synthetic-ablation

> **SYNTHETIC DATA.** These numbers come from generated laptops, not real ones. They show that the pipeline works. They say nothing about how well idle time can be predicted in reality, and must not be reported as findings.

1,568 runs: 49 submission times, 2 seeds each, 5 laptops. In 0.0% of the runs some jobs were still unfinished after 48 hours; their makespan counts as that limit.

## predictive_q20 against reactive_longest_idle

`reduction` is how much lower the average is (negative: higher, so worse), with a 95% interval. `p_holm` is the Wilcoxon signed-rank p-value corrected for testing several metrics; below 0.05 counts as a real difference. `gap_closed` is the share of what perfect predictions would gain.

Windows overlap when jobs run for longer than 6 hours, so they are not fully independent and the p-values are somewhat optimistic.

| variant | workload | metric | windows | baseline_mean | candidate_mean | reduction | ci_low | ci_high | p | p_holm |
|---|---|---|---|---|---|---|---|---|---|---|
| default | hpo_medium | wasted_compute_sec | 49 | 2607.682 | 2530.575 | 0.030 | -0.082 | 0.128 | 0.545 | 1.000 |
| default | hpo_medium | preemptions | 49 | 8.816 | 8.776 | 0.005 | -0.038 | 0.047 | 0.637 | 1.000 |
| default | hpo_medium | migrations | 49 | 3.633 | 3.643 | -0.003 | -0.075 | 0.063 | 0.867 | 1.000 |
| default | hpo_medium | makespan_sec | 49 | 20062.497 | 22118.975 | -0.103 | -0.135 | -0.076 | <0.001 | <0.001 |
| default | hpo_medium | mean_queue_wait_sec | 49 | 1341.103 | 1509.936 | -0.126 | -0.181 | -0.084 | <0.001 | <0.001 |
| default | hpo_medium | mean_jct_sec | 49 | 2405.600 | 2623.453 | -0.091 | -0.123 | -0.065 | <0.001 | <0.001 |
| default | arrivals_low | wasted_compute_sec | 49 | 5165.963 | 4636.639 | 0.102 | -0.023 | 0.212 | 0.142 | 0.398 |
| default | arrivals_low | preemptions | 49 | 6.816 | 6.571 | 0.036 | -0.033 | 0.098 | 0.133 | 0.398 |
| default | arrivals_low | migrations | 49 | 3.051 | 3.020 | 0.010 | -0.089 | 0.096 | 0.649 | 0.649 |
| default | arrivals_low | makespan_sec | 49 | 25755.334 | 27303.913 | -0.060 | -0.090 | -0.032 | <0.001 | <0.001 |
| default | arrivals_low | mean_queue_wait_sec | 49 | 2386.827 | 2826.465 | -0.184 | -0.294 | -0.111 | <0.001 | <0.001 |
| default | arrivals_low | mean_jct_sec | 49 | 4272.158 | 4815.156 | -0.127 | -0.178 | -0.084 | <0.001 | <0.001 |

## Averages

| variant | workload | policy | completed_share | goodput | harvest_ratio | makespan_sec | mean_jct_sec | mean_queue_wait_sec | migrations | node_losses | preemptions | useful_compute_sec | wasted_compute_sec |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| default | hpo_medium | reactive_longest_idle | 1.000 | 0.929 | 0.976 | 20062.497 | 2405.600 | 1341.103 | 3.633 | 1.459 | 8.816 | 32801.338 | 2607.682 |
| default | hpo_medium | predictive_q20 | 1.000 | 0.931 | 0.866 | 22118.975 | 2623.453 | 1509.936 | 3.643 | 1.388 | 8.776 | 32235.139 | 2530.575 |
| default | hpo_medium | predictive_B1 | 1.000 | 0.929 | 0.857 | 22104.972 | 2620.523 | 1508.308 | 3.592 | 1.449 | 8.765 | 32041.547 | 2560.998 |
| default | hpo_medium | predictive_B2 | 1.000 | 0.929 | 0.858 | 22152.098 | 2624.566 | 1509.695 | 3.633 | 1.439 | 8.724 | 32135.262 | 2587.104 |
| default | hpo_medium | predictive_M2 | 1.000 | 0.927 | 0.945 | 20662.563 | 2464.882 | 1379.701 | 3.571 | 1.439 | 8.704 | 32563.096 | 2715.739 |
| default | hpo_medium | predictive_M1_no_time | 1.000 | 0.925 | 0.850 | 22706.947 | 2659.434 | 1518.916 | 3.827 | 1.388 | 9.031 | 32073.838 | 2809.374 |
| default | hpo_medium | predictive_M1_no_current | 1.000 | 0.932 | 0.865 | 22189.380 | 2613.840 | 1496.353 | 3.500 | 1.480 | 8.724 | 32223.129 | 2504.339 |
| default | hpo_medium | predictive_M1_no_history | 1.000 | 0.931 | 0.858 | 22234.189 | 2625.920 | 1508.016 | 3.704 | 1.408 | 8.888 | 32097.595 | 2519.708 |
| default | arrivals_low | reactive_longest_idle | 1.000 | 0.826 | 0.541 | 25755.334 | 4272.158 | 2386.827 | 3.051 | 1.173 | 6.816 | 20668.180 | 5165.963 |
| default | arrivals_low | predictive_q20 | 1.000 | 0.842 | 0.495 | 27303.913 | 4815.156 | 2826.465 | 3.020 | 1.031 | 6.571 | 20339.327 | 4636.639 |
| default | arrivals_low | predictive_B1 | 1.000 | 0.840 | 0.496 | 27285.239 | 4788.280 | 2815.234 | 3.000 | 1.092 | 6.704 | 20242.165 | 4660.868 |
| default | arrivals_low | predictive_B2 | 1.000 | 0.837 | 0.498 | 27287.970 | 4822.341 | 2830.837 | 3.082 | 1.112 | 6.694 | 20273.607 | 4777.182 |
| default | arrivals_low | predictive_M2 | 1.000 | 0.835 | 0.510 | 26988.010 | 4621.381 | 2614.479 | 2.908 | 1.143 | 6.480 | 20397.149 | 4857.629 |
| default | arrivals_low | predictive_M1_no_time | 1.000 | 0.840 | 0.496 | 27444.383 | 4812.826 | 2793.943 | 3.143 | 1.051 | 6.878 | 20318.863 | 4752.276 |
| default | arrivals_low | predictive_M1_no_current | 1.000 | 0.837 | 0.497 | 27462.139 | 4780.483 | 2776.105 | 3.051 | 1.112 | 6.755 | 20317.752 | 4727.323 |
| default | arrivals_low | predictive_M1_no_history | 1.000 | 0.841 | 0.494 | 27309.579 | 4827.288 | 2837.357 | 3.031 | 1.041 | 6.735 | 20257.530 | 4619.359 |

## Figures

![wasted_compute.png](wasted_compute.png)

![preemptions.png](preemptions.png)

![makespan.png](makespan.png)
