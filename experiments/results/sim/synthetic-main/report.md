# Simulation: synthetic-main

> **SYNTHETIC DATA.** These numbers come from generated laptops, not real ones. They show that the pipeline works. They say nothing about how well idle time can be predicted in reality, and must not be reported as findings.

7,350 runs: 49 submission times, 5 seeds each, 5 laptops. In 0.0% of the runs some jobs were still unfinished after 48 hours; their makespan counts as that limit.

## predictive_q20 against reactive_longest_idle

`reduction` is how much lower the average is (negative: higher, so worse), with a 95% interval. `p_holm` is the Wilcoxon signed-rank p-value corrected for testing several metrics; below 0.05 counts as a real difference. `gap_closed` is the share of what perfect predictions would gain.

Windows overlap when jobs run for longer than 6 hours, so they are not fully independent and the p-values are somewhat optimistic.

| variant | workload | metric | windows | baseline_mean | candidate_mean | reduction | ci_low | ci_high | p | gap_closed | p_holm |
|---|---|---|---|---|---|---|---|---|---|---|---|
| default | hpo_short | wasted_compute_sec | 49 | 163.992 | 149.503 | 0.088 | 0.001 | 0.177 | 0.115 | 0.103 | 0.536 |
| default | hpo_short | preemptions | 49 | 2.004 | 1.963 | 0.020 | 0.004 | 0.039 | 0.011 | 0.025 | 0.066 |
| default | hpo_short | migrations | 49 | 0.878 | 0.857 | 0.023 | -0.005 | 0.058 | 0.343 | 0.027 | 0.944 |
| default | hpo_short | makespan_sec | 49 | 5056.376 | 5070.971 | -0.003 | -0.007 | 0.001 | 0.381 | nan | 0.944 |
| default | hpo_short | mean_queue_wait_sec | 49 | 368.127 | 367.393 | 0.002 | -0.011 | 0.018 | 0.107 | nan | 0.536 |
| default | hpo_short | mean_jct_sec | 49 | 600.073 | 601.330 | -0.002 | -0.005 | 0.001 | 0.315 | nan | 0.944 |
| default | hpo_medium | wasted_compute_sec | 49 | 2589.050 | 2491.584 | 0.038 | -0.037 | 0.105 | 0.169 | 0.137 | 0.508 |
| default | hpo_medium | preemptions | 49 | 8.747 | 8.718 | 0.003 | -0.037 | 0.043 | 0.717 | 0.012 | 1.000 |
| default | hpo_medium | migrations | 49 | 3.669 | 3.596 | 0.020 | -0.042 | 0.076 | 0.512 | 0.081 | 1.000 |
| default | hpo_medium | makespan_sec | 49 | 20125.313 | 22191.772 | -0.103 | -0.134 | -0.077 | <0.001 | nan | <0.001 |
| default | hpo_medium | mean_queue_wait_sec | 49 | 1340.541 | 1517.296 | -0.132 | -0.185 | -0.091 | <0.001 | nan | <0.001 |
| default | hpo_medium | mean_jct_sec | 49 | 2402.394 | 2625.374 | -0.093 | -0.124 | -0.068 | <0.001 | nan | <0.001 |
| default | hpo_long | wasted_compute_sec | 49 | 28248.874 | 27452.917 | 0.028 | -0.013 | 0.067 | 0.075 | 0.338 | 0.299 |
| default | hpo_long | preemptions | 49 | 30.984 | 30.955 | 0.001 | -0.017 | 0.017 | 0.461 | 0.020 | 1.000 |
| default | hpo_long | migrations | 49 | 12.661 | 12.608 | 0.004 | -0.025 | 0.030 | 0.476 | 0.084 | 1.000 |
| default | hpo_long | makespan_sec | 49 | 68994.923 | 71869.930 | -0.042 | -0.059 | -0.026 | <0.001 | nan | <0.001 |
| default | hpo_long | mean_queue_wait_sec | 49 | 3797.234 | 3791.310 | 0.002 | -0.027 | 0.025 | 0.502 | 0.077 | 1.000 |
| default | hpo_long | mean_jct_sec | 49 | 8007.980 | 8316.567 | -0.039 | -0.053 | -0.026 | <0.001 | nan | <0.001 |
| default | arrivals_low | wasted_compute_sec | 49 | 5830.593 | 5377.285 | 0.078 | -0.019 | 0.160 | 0.014 | 0.266 | 0.042 |
| default | arrivals_low | preemptions | 49 | 7.127 | 6.914 | 0.030 | -0.017 | 0.073 | 0.192 | 0.096 | 0.384 |
| default | arrivals_low | migrations | 49 | 3.184 | 3.147 | 0.012 | -0.076 | 0.087 | 0.438 | 0.038 | 0.438 |
| default | arrivals_low | makespan_sec | 49 | 26379.415 | 27925.774 | -0.059 | -0.087 | -0.032 | <0.001 | -4.422 | <0.001 |
| default | arrivals_low | mean_queue_wait_sec | 49 | 2540.895 | 3005.188 | -0.183 | -0.273 | -0.121 | <0.001 | -25.699 | <0.001 |
| default | arrivals_low | mean_jct_sec | 49 | 4467.484 | 5070.638 | -0.135 | -0.183 | -0.097 | <0.001 | -4.157 | <0.001 |
| default | arrivals_high | wasted_compute_sec | 49 | 18275.165 | 17626.274 | 0.036 | 0.003 | 0.067 | 0.032 | 0.290 | 0.060 |
| default | arrivals_high | preemptions | 49 | 24.420 | 24.073 | 0.014 | 0.004 | 0.025 | 0.007 | 0.215 | 0.034 |
| default | arrivals_high | migrations | 49 | 9.902 | 9.690 | 0.021 | 0.003 | 0.042 | 0.011 | 0.327 | 0.034 |
| default | arrivals_high | makespan_sec | 49 | 56267.211 | 56724.911 | -0.008 | -0.017 | 0.002 | 0.030 | -0.398 | 0.060 |
| default | arrivals_high | mean_queue_wait_sec | 49 | 16194.906 | 16427.097 | -0.014 | -0.025 | -0.005 | 0.007 | -0.485 | 0.034 |
| default | arrivals_high | mean_jct_sec | 49 | 17966.996 | 18347.459 | -0.021 | -0.031 | -0.012 | <0.001 | -0.902 | <0.001 |

## Averages

| variant | workload | policy | completed_share | goodput | harvest_ratio | makespan_sec | mean_jct_sec | mean_queue_wait_sec | migrations | node_losses | preemptions | useful_compute_sec | wasted_compute_sec |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| default | hpo_short | fifo_any | 1.000 | 0.981 | 0.973 | 5049.787 | 599.803 | 368.159 | 0.865 | 0.437 | 1.992 | 7996.280 | 161.749 |
| default | hpo_short | random | 1.000 | 0.981 | 0.973 | 5048.305 | 599.605 | 368.027 | 0.873 | 0.437 | 2.000 | 7994.166 | 160.738 |
| default | hpo_short | reactive_longest_idle | 1.000 | 0.981 | 0.972 | 5056.376 | 600.073 | 368.127 | 0.878 | 0.429 | 2.004 | 7998.832 | 163.992 |
| default | hpo_short | predictive_q50 | 1.000 | 0.981 | 0.973 | 5049.115 | 599.914 | 368.178 | 0.865 | 0.433 | 1.980 | 7996.049 | 162.671 |
| default | hpo_short | predictive_q20 | 1.000 | 0.982 | 0.967 | 5070.971 | 601.330 | 367.393 | 0.857 | 0.404 | 1.963 | 7992.295 | 149.503 |
| default | hpo_short | oracle_perfect | 1.000 | 0.997 | 0.939 | 5142.106 | 611.257 | 404.012 | 0.118 | 0.037 | 0.339 | 7991.154 | 23.323 |
| default | hpo_medium | fifo_any | 1.000 | 0.929 | 0.974 | 20141.182 | 2403.962 | 1340.288 | 3.673 | 1.486 | 8.743 | 32794.622 | 2612.373 |
| default | hpo_medium | random | 1.000 | 0.930 | 0.974 | 20136.097 | 2402.687 | 1339.852 | 3.678 | 1.478 | 8.747 | 32796.662 | 2586.492 |
| default | hpo_medium | reactive_longest_idle | 1.000 | 0.930 | 0.974 | 20125.313 | 2402.394 | 1340.541 | 3.669 | 1.469 | 8.747 | 32779.607 | 2589.050 |
| default | hpo_medium | predictive_q50 | 1.000 | 0.931 | 0.967 | 20224.148 | 2410.362 | 1339.299 | 3.584 | 1.453 | 8.649 | 32749.685 | 2529.039 |
| default | hpo_medium | predictive_q20 | 1.000 | 0.932 | 0.863 | 22191.772 | 2625.374 | 1517.296 | 3.596 | 1.400 | 8.718 | 32175.020 | 2491.584 |
| default | hpo_medium | oracle_perfect | 1.000 | 0.948 | 0.930 | 20556.653 | 2447.696 | 1416.715 | 2.763 | 1.053 | 6.339 | 32716.812 | 1877.095 |
| default | hpo_long | fifo_any | 1.000 | 0.780 | 0.965 | 68966.658 | 8001.146 | 3792.497 | 12.645 | 5.359 | 30.992 | 96342.524 | 28183.044 |
| default | hpo_long | random | 1.000 | 0.779 | 0.965 | 68947.833 | 7999.834 | 3790.927 | 12.633 | 5.388 | 31.008 | 96316.761 | 28219.800 |
| default | hpo_long | reactive_longest_idle | 1.000 | 0.780 | 0.965 | 68994.923 | 8007.980 | 3797.234 | 12.661 | 5.392 | 30.984 | 96392.678 | 28248.874 |
| default | hpo_long | predictive_q50 | 1.000 | 0.786 | 0.939 | 69947.525 | 8115.879 | 3698.972 | 12.359 | 5.257 | 30.433 | 95787.338 | 27085.497 |
| default | hpo_long | predictive_q20 | 1.000 | 0.784 | 0.918 | 71869.930 | 8316.567 | 3791.310 | 12.608 | 5.314 | 30.955 | 96164.119 | 27452.917 |
| default | hpo_long | oracle_perfect | 1.000 | 0.794 | 0.940 | 69094.015 | 8047.902 | 3720.703 | 12.029 | 5.057 | 29.535 | 96160.892 | 25893.500 |
| default | arrivals_low | fifo_any | 1.000 | 0.818 | 0.554 | 26232.005 | 4532.561 | 2595.397 | 3.057 | 1.188 | 7.045 | 21222.807 | 5837.684 |
| default | arrivals_low | random | 1.000 | 0.819 | 0.553 | 26204.790 | 4513.486 | 2583.909 | 3.147 | 1.155 | 7.090 | 21012.564 | 5820.780 |
| default | arrivals_low | reactive_longest_idle | 1.000 | 0.817 | 0.549 | 26379.415 | 4467.484 | 2540.895 | 3.184 | 1.176 | 7.127 | 20951.651 | 5830.593 |
| default | arrivals_low | predictive_q50 | 1.000 | 0.832 | 0.523 | 27243.219 | 4669.099 | 2663.406 | 3.053 | 1.102 | 6.890 | 20780.664 | 5214.723 |
| default | arrivals_low | predictive_q20 | 1.000 | 0.828 | 0.511 | 27925.774 | 5070.638 | 3005.188 | 3.147 | 1.143 | 6.914 | 20596.885 | 5377.285 |
| default | arrivals_low | oracle_perfect | 1.000 | 0.869 | 0.521 | 26029.687 | 4322.395 | 2522.828 | 2.224 | 0.771 | 4.910 | 20944.699 | 4125.004 |
| default | arrivals_high | fifo_any | 1.000 | 0.822 | 0.936 | 56525.644 | 17995.769 | 16209.017 | 9.992 | 4.302 | 24.596 | 80602.009 | 18491.811 |
| default | arrivals_high | random | 1.000 | 0.823 | 0.937 | 56199.246 | 17939.195 | 16163.048 | 9.927 | 4.298 | 24.437 | 80580.444 | 18238.610 |
| default | arrivals_high | reactive_longest_idle | 1.000 | 0.823 | 0.938 | 56267.211 | 17966.996 | 16194.906 | 9.902 | 4.273 | 24.420 | 80525.969 | 18275.165 |
| default | arrivals_high | predictive_q50 | 1.000 | 0.831 | 0.929 | 56007.794 | 17881.010 | 16003.899 | 9.649 | 4.224 | 23.992 | 80495.736 | 17275.826 |
| default | arrivals_high | predictive_q20 | 1.000 | 0.827 | 0.919 | 56724.911 | 18347.459 | 16427.097 | 9.690 | 4.220 | 24.073 | 80341.816 | 17626.274 |
| default | arrivals_high | oracle_perfect | 1.000 | 0.841 | 0.933 | 55118.461 | 17545.190 | 15716.009 | 9.253 | 3.918 | 22.804 | 80641.074 | 16038.388 |

## Figures

![wasted_compute.png](wasted_compute.png)

![preemptions.png](preemptions.png)

![makespan.png](makespan.png)
