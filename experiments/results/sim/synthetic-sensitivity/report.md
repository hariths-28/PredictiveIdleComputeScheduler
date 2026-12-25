# Simulation: synthetic-sensitivity

> **SYNTHETIC DATA.** These numbers come from generated laptops, not real ones. They show that the pipeline works. They say nothing about how well idle time can be predicted in reality, and must not be reported as findings.

5,488 runs: 49 submission times, 2 seeds each, 5 laptops. In 0.0% of the runs some jobs were still unfinished after 48 hours; their makespan counts as that limit.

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
| migrate_after_1min | hpo_medium | wasted_compute_sec | 49 | 3689.612 | 3850.760 | -0.044 | -0.134 | 0.043 | 0.554 | 1.000 |
| migrate_after_1min | hpo_medium | preemptions | 49 | 9.102 | 9.153 | -0.006 | -0.053 | 0.041 | 0.878 | 1.000 |
| migrate_after_1min | hpo_medium | migrations | 49 | 6.224 | 6.327 | -0.016 | -0.072 | 0.036 | 0.880 | 1.000 |
| migrate_after_1min | hpo_medium | makespan_sec | 49 | 20658.682 | 23178.322 | -0.122 | -0.167 | -0.085 | <0.001 | <0.001 |
| migrate_after_1min | hpo_medium | mean_queue_wait_sec | 49 | 1403.945 | 1519.361 | -0.082 | -0.130 | -0.043 | <0.001 | <0.001 |
| migrate_after_1min | hpo_medium | mean_jct_sec | 49 | 2459.540 | 2713.178 | -0.103 | -0.134 | -0.077 | <0.001 | <0.001 |
| migrate_after_1min | arrivals_low | wasted_compute_sec | 49 | 7461.918 | 6466.837 | 0.133 | 0.011 | 0.235 | 0.019 | 0.057 |
| migrate_after_1min | arrivals_low | preemptions | 49 | 7.398 | 7.051 | 0.047 | -0.021 | 0.109 | 0.080 | 0.159 |
| migrate_after_1min | arrivals_low | migrations | 49 | 5.153 | 5.061 | 0.018 | -0.053 | 0.081 | 0.316 | 0.316 |
| migrate_after_1min | arrivals_low | makespan_sec | 49 | 26563.755 | 28457.924 | -0.071 | -0.121 | -0.026 | <0.001 | <0.001 |
| migrate_after_1min | arrivals_low | mean_queue_wait_sec | 49 | 2646.054 | 2864.876 | -0.083 | -0.185 | -0.013 | 0.006 | 0.023 |
| migrate_after_1min | arrivals_low | mean_jct_sec | 49 | 4629.497 | 5077.908 | -0.097 | -0.157 | -0.049 | <0.001 | <0.001 |
| migrate_after_15min | hpo_medium | wasted_compute_sec | 49 | 2577.855 | 2539.146 | 0.015 | -0.080 | 0.102 | 0.814 | 1.000 |
| migrate_after_15min | hpo_medium | preemptions | 49 | 8.837 | 8.929 | -0.010 | -0.059 | 0.035 | 0.911 | 1.000 |
| migrate_after_15min | hpo_medium | migrations | 49 | 3.592 | 3.673 | -0.023 | -0.105 | 0.046 | 0.936 | 1.000 |
| migrate_after_15min | hpo_medium | makespan_sec | 49 | 20308.140 | 22837.916 | -0.125 | -0.177 | -0.084 | <0.001 | <0.001 |
| migrate_after_15min | hpo_medium | mean_queue_wait_sec | 49 | 1290.013 | 1467.412 | -0.138 | -0.195 | -0.093 | <0.001 | <0.001 |
| migrate_after_15min | hpo_medium | mean_jct_sec | 49 | 2408.950 | 2646.534 | -0.099 | -0.132 | -0.072 | <0.001 | <0.001 |
| migrate_after_15min | arrivals_low | wasted_compute_sec | 49 | 5053.466 | 5023.127 | 0.006 | -0.138 | 0.140 | 0.295 | 0.591 |
| migrate_after_15min | arrivals_low | preemptions | 49 | 6.867 | 6.765 | 0.015 | -0.058 | 0.080 | 0.149 | 0.446 |
| migrate_after_15min | arrivals_low | migrations | 49 | 3.041 | 3.184 | -0.047 | -0.160 | 0.052 | 0.900 | 0.900 |
| migrate_after_15min | arrivals_low | makespan_sec | 49 | 26030.264 | 28008.200 | -0.076 | -0.114 | -0.040 | <0.001 | <0.001 |
| migrate_after_15min | arrivals_low | mean_queue_wait_sec | 49 | 2327.107 | 2783.045 | -0.196 | -0.319 | -0.118 | <0.001 | <0.001 |
| migrate_after_15min | arrivals_low | mean_jct_sec | 49 | 4324.945 | 4963.270 | -0.148 | -0.209 | -0.099 | <0.001 | <0.001 |
| no_safety_buffer | hpo_medium | wasted_compute_sec | 49 | 2607.682 | 2583.319 | 0.009 | -0.114 | 0.122 | 0.933 | 1.000 |
| no_safety_buffer | hpo_medium | preemptions | 49 | 8.816 | 8.663 | 0.017 | -0.021 | 0.056 | 0.336 | 1.000 |
| no_safety_buffer | hpo_medium | migrations | 49 | 3.633 | 3.582 | 0.014 | -0.068 | 0.085 | 0.507 | 1.000 |
| no_safety_buffer | hpo_medium | makespan_sec | 49 | 20062.497 | 21947.709 | -0.094 | -0.125 | -0.068 | <0.001 | <0.001 |
| no_safety_buffer | hpo_medium | mean_queue_wait_sec | 49 | 1341.103 | 1482.586 | -0.105 | -0.154 | -0.068 | <0.001 | <0.001 |
| no_safety_buffer | hpo_medium | mean_jct_sec | 49 | 2405.600 | 2594.503 | -0.079 | -0.106 | -0.055 | <0.001 | <0.001 |
| no_safety_buffer | arrivals_low | wasted_compute_sec | 49 | 5165.963 | 4678.077 | 0.094 | -0.045 | 0.210 | 0.105 | 0.316 |
| no_safety_buffer | arrivals_low | preemptions | 49 | 6.816 | 6.643 | 0.025 | -0.047 | 0.089 | 0.239 | 0.477 |
| no_safety_buffer | arrivals_low | migrations | 49 | 3.051 | 3.061 | -0.003 | -0.111 | 0.089 | 0.828 | 0.828 |
| no_safety_buffer | arrivals_low | makespan_sec | 49 | 25755.334 | 27397.640 | -0.064 | -0.096 | -0.034 | <0.001 | <0.001 |
| no_safety_buffer | arrivals_low | mean_queue_wait_sec | 49 | 2386.827 | 2800.243 | -0.173 | -0.279 | -0.100 | <0.001 | <0.001 |
| no_safety_buffer | arrivals_low | mean_jct_sec | 49 | 4272.158 | 4786.598 | -0.120 | -0.173 | -0.076 | <0.001 | <0.001 |
| safety_buffer_5min | hpo_medium | wasted_compute_sec | 49 | 2607.682 | 2739.732 | -0.051 | -0.157 | 0.047 | 0.378 | 0.586 |
| safety_buffer_5min | hpo_medium | preemptions | 49 | 8.816 | 9.051 | -0.027 | -0.072 | 0.018 | 0.293 | 0.586 |
| safety_buffer_5min | hpo_medium | migrations | 49 | 3.633 | 3.827 | -0.053 | -0.132 | 0.016 | 0.162 | 0.485 |
| safety_buffer_5min | hpo_medium | makespan_sec | 49 | 20062.497 | 23564.409 | -0.175 | -0.230 | -0.129 | <0.001 | <0.001 |
| safety_buffer_5min | hpo_medium | mean_queue_wait_sec | 49 | 1341.103 | 1584.600 | -0.182 | -0.248 | -0.130 | <0.001 | <0.001 |
| safety_buffer_5min | hpo_medium | mean_jct_sec | 49 | 2405.600 | 2745.319 | -0.141 | -0.180 | -0.109 | <0.001 | <0.001 |
| safety_buffer_5min | arrivals_low | wasted_compute_sec | 49 | 5165.963 | 5053.355 | 0.022 | -0.132 | 0.156 | 0.745 | 1.000 |
| safety_buffer_5min | arrivals_low | preemptions | 49 | 6.816 | 6.745 | 0.010 | -0.070 | 0.085 | 0.601 | 1.000 |
| safety_buffer_5min | arrivals_low | migrations | 49 | 3.051 | 3.143 | -0.030 | -0.139 | 0.070 | 0.723 | 1.000 |
| safety_buffer_5min | arrivals_low | makespan_sec | 49 | 25755.334 | 27837.764 | -0.081 | -0.118 | -0.046 | <0.001 | <0.001 |
| safety_buffer_5min | arrivals_low | mean_queue_wait_sec | 49 | 2386.827 | 2976.948 | -0.247 | -0.384 | -0.161 | <0.001 | <0.001 |
| safety_buffer_5min | arrivals_low | mean_jct_sec | 49 | 4272.158 | 5051.319 | -0.182 | -0.246 | -0.132 | <0.001 | <0.001 |
| exact_runtimes | hpo_medium | wasted_compute_sec | 49 | 2514.708 | 2334.776 | 0.072 | -0.036 | 0.167 | 0.262 | 0.724 |
| exact_runtimes | hpo_medium | preemptions | 49 | 8.704 | 8.653 | 0.006 | -0.039 | 0.049 | 0.470 | 0.724 |
| exact_runtimes | hpo_medium | migrations | 49 | 3.663 | 3.510 | 0.042 | -0.032 | 0.106 | 0.241 | 0.724 |
| exact_runtimes | hpo_medium | makespan_sec | 49 | 19977.953 | 21798.852 | -0.091 | -0.124 | -0.065 | <0.001 | <0.001 |
| exact_runtimes | hpo_medium | mean_queue_wait_sec | 49 | 1344.106 | 1503.588 | -0.119 | -0.169 | -0.080 | <0.001 | <0.001 |
| exact_runtimes | hpo_medium | mean_jct_sec | 49 | 2384.064 | 2591.354 | -0.087 | -0.118 | -0.063 | <0.001 | <0.001 |
| exact_runtimes | arrivals_low | wasted_compute_sec | 49 | 4926.401 | 4343.092 | 0.118 | 0.007 | 0.217 | 0.005 | 0.015 |
| exact_runtimes | arrivals_low | preemptions | 49 | 6.755 | 6.408 | 0.051 | -0.012 | 0.104 | 0.026 | 0.052 |
| exact_runtimes | arrivals_low | migrations | 49 | 3.041 | 2.990 | 0.017 | -0.073 | 0.092 | 0.431 | 0.431 |
| exact_runtimes | arrivals_low | makespan_sec | 49 | 25372.328 | 27135.654 | -0.069 | -0.115 | -0.036 | <0.001 | <0.001 |
| exact_runtimes | arrivals_low | mean_queue_wait_sec | 49 | 2335.866 | 2666.321 | -0.141 | -0.247 | -0.074 | <0.001 | <0.001 |
| exact_runtimes | arrivals_low | mean_jct_sec | 49 | 4175.600 | 4633.769 | -0.110 | -0.165 | -0.067 | <0.001 | <0.001 |
| poor_runtime_guesses | hpo_medium | wasted_compute_sec | 49 | 4516.303 | 4270.281 | 0.054 | -0.060 | 0.161 | 0.310 | 0.930 |
| poor_runtime_guesses | hpo_medium | preemptions | 49 | 10.061 | 9.929 | 0.013 | -0.025 | 0.050 | 0.547 | 1.000 |
| poor_runtime_guesses | hpo_medium | migrations | 49 | 4.214 | 4.163 | 0.012 | -0.048 | 0.068 | 0.687 | 1.000 |
| poor_runtime_guesses | hpo_medium | makespan_sec | 49 | 23335.136 | 25646.652 | -0.099 | -0.136 | -0.068 | <0.001 | <0.001 |
| poor_runtime_guesses | hpo_medium | mean_queue_wait_sec | 49 | 1454.203 | 1645.254 | -0.131 | -0.182 | -0.088 | <0.001 | <0.001 |
| poor_runtime_guesses | hpo_medium | mean_jct_sec | 49 | 2704.183 | 2965.870 | -0.097 | -0.127 | -0.069 | <0.001 | <0.001 |
| poor_runtime_guesses | arrivals_low | wasted_compute_sec | 49 | 8288.990 | 7501.231 | 0.095 | -0.093 | 0.258 | 0.171 | 0.330 |
| poor_runtime_guesses | arrivals_low | preemptions | 49 | 8.306 | 7.786 | 0.063 | -0.007 | 0.127 | 0.055 | 0.165 |
| poor_runtime_guesses | arrivals_low | migrations | 49 | 3.724 | 3.459 | 0.071 | -0.023 | 0.160 | 0.165 | 0.330 |
| poor_runtime_guesses | arrivals_low | makespan_sec | 49 | 29512.920 | 30383.696 | -0.030 | -0.086 | 0.026 | 0.001 | 0.006 |
| poor_runtime_guesses | arrivals_low | mean_queue_wait_sec | 49 | 2901.803 | 3225.765 | -0.112 | -0.197 | -0.051 | <0.001 | <0.001 |
| poor_runtime_guesses | arrivals_low | mean_jct_sec | 49 | 5237.451 | 5656.212 | -0.080 | -0.138 | -0.032 | 0.001 | 0.006 |

## Averages

| variant | workload | policy | completed_share | goodput | harvest_ratio | makespan_sec | mean_jct_sec | mean_queue_wait_sec | migrations | node_losses | preemptions | useful_compute_sec | wasted_compute_sec |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| default | hpo_medium | reactive_longest_idle | 1.000 | 0.929 | 0.976 | 20062.497 | 2405.600 | 1341.103 | 3.633 | 1.459 | 8.816 | 32801.338 | 2607.682 |
| default | hpo_medium | predictive_q10 | 1.000 | 0.925 | 0.802 | 24205.506 | 2843.104 | 1664.924 | 3.867 | 1.541 | 8.918 | 32553.911 | 2773.487 |
| default | hpo_medium | predictive_q20 | 1.000 | 0.931 | 0.866 | 22118.975 | 2623.453 | 1509.936 | 3.643 | 1.388 | 8.776 | 32235.139 | 2530.575 |
| default | hpo_medium | predictive_q50 | 1.000 | 0.932 | 0.969 | 20225.136 | 2414.023 | 1341.882 | 3.551 | 1.480 | 8.643 | 32781.784 | 2522.498 |
| default | arrivals_low | reactive_longest_idle | 1.000 | 0.826 | 0.541 | 25755.334 | 4272.158 | 2386.827 | 3.051 | 1.173 | 6.816 | 20668.180 | 5165.963 |
| default | arrivals_low | predictive_q10 | 1.000 | 0.830 | 0.495 | 27893.288 | 5131.375 | 3040.602 | 3.173 | 1.112 | 6.765 | 20302.109 | 5101.097 |
| default | arrivals_low | predictive_q20 | 1.000 | 0.842 | 0.495 | 27303.913 | 4815.156 | 2826.465 | 3.020 | 1.031 | 6.571 | 20339.327 | 4636.639 |
| default | arrivals_low | predictive_q50 | 1.000 | 0.841 | 0.512 | 26605.479 | 4439.865 | 2490.889 | 2.827 | 1.102 | 6.459 | 20556.114 | 4501.527 |
| migrate_after_1min | hpo_medium | reactive_longest_idle | 1.000 | 0.902 | 0.974 | 20658.682 | 2459.540 | 1403.945 | 6.224 | 1.571 | 9.102 | 32710.331 | 3689.612 |
| migrate_after_1min | hpo_medium | predictive_q10 | 1.000 | 0.896 | 0.798 | 25313.321 | 2953.927 | 1669.385 | 6.429 | 1.561 | 9.122 | 32438.040 | 3988.613 |
| migrate_after_1min | hpo_medium | predictive_q20 | 1.000 | 0.898 | 0.865 | 23178.322 | 2713.178 | 1519.361 | 6.327 | 1.480 | 9.153 | 32081.640 | 3850.760 |
| migrate_after_1min | hpo_medium | predictive_q50 | 1.000 | 0.902 | 0.965 | 20881.793 | 2470.556 | 1386.844 | 6.224 | 1.531 | 9.092 | 32738.252 | 3724.211 |
| migrate_after_1min | arrivals_low | reactive_longest_idle | 1.000 | 0.764 | 0.555 | 26563.755 | 4629.497 | 2646.054 | 5.153 | 1.235 | 7.398 | 20323.070 | 7461.918 |
| migrate_after_1min | arrivals_low | predictive_q10 | 1.000 | 0.786 | 0.512 | 28279.925 | 5333.028 | 3054.173 | 5.061 | 1.143 | 7.092 | 20014.550 | 6558.938 |
| migrate_after_1min | arrivals_low | predictive_q20 | 1.000 | 0.791 | 0.507 | 28457.924 | 5077.908 | 2864.876 | 5.061 | 1.051 | 7.051 | 20010.285 | 6466.837 |
| migrate_after_1min | arrivals_low | predictive_q50 | 1.000 | 0.792 | 0.519 | 27763.000 | 4699.489 | 2588.458 | 4.980 | 1.092 | 7.194 | 20222.213 | 6578.883 |
| migrate_after_15min | hpo_medium | reactive_longest_idle | 1.000 | 0.931 | 0.969 | 20308.140 | 2408.950 | 1290.013 | 3.592 | 1.500 | 8.837 | 32860.568 | 2577.855 |
| migrate_after_15min | hpo_medium | predictive_q10 | 1.000 | 0.927 | 0.793 | 24495.155 | 2861.117 | 1634.003 | 3.745 | 1.520 | 8.888 | 32572.928 | 2707.057 |
| migrate_after_15min | hpo_medium | predictive_q20 | 1.000 | 0.931 | 0.851 | 22837.916 | 2646.534 | 1467.412 | 3.673 | 1.429 | 8.929 | 32182.835 | 2539.146 |
| migrate_after_15min | hpo_medium | predictive_q50 | 1.000 | 0.934 | 0.963 | 20235.725 | 2407.415 | 1290.677 | 3.418 | 1.510 | 8.582 | 32795.101 | 2419.754 |
| migrate_after_15min | arrivals_low | reactive_longest_idle | 1.000 | 0.827 | 0.533 | 26030.264 | 4324.945 | 2327.107 | 3.041 | 1.153 | 6.867 | 20703.281 | 5053.466 |
| migrate_after_15min | arrivals_low | predictive_q10 | 1.000 | 0.832 | 0.489 | 28147.457 | 5203.316 | 2966.327 | 3.153 | 1.143 | 6.755 | 20229.244 | 5073.388 |
| migrate_after_15min | arrivals_low | predictive_q20 | 1.000 | 0.835 | 0.488 | 28008.200 | 4963.270 | 2783.045 | 3.184 | 1.112 | 6.765 | 20187.512 | 5023.127 |
| migrate_after_15min | arrivals_low | predictive_q50 | 1.000 | 0.842 | 0.502 | 27089.981 | 4432.185 | 2400.424 | 2.806 | 1.143 | 6.459 | 20520.869 | 4389.033 |
| no_safety_buffer | hpo_medium | reactive_longest_idle | 1.000 | 0.929 | 0.976 | 20062.497 | 2405.600 | 1341.103 | 3.633 | 1.459 | 8.816 | 32801.338 | 2607.682 |
| no_safety_buffer | hpo_medium | predictive_q10 | 1.000 | 0.925 | 0.806 | 24275.390 | 2829.358 | 1650.560 | 3.878 | 1.541 | 8.796 | 32563.827 | 2824.372 |
| no_safety_buffer | hpo_medium | predictive_q20 | 1.000 | 0.930 | 0.874 | 21947.709 | 2594.503 | 1482.586 | 3.582 | 1.388 | 8.663 | 32168.485 | 2583.319 |
| no_safety_buffer | hpo_medium | predictive_q50 | 1.000 | 0.931 | 0.972 | 20189.043 | 2411.913 | 1339.438 | 3.592 | 1.490 | 8.714 | 32790.654 | 2549.462 |
| no_safety_buffer | arrivals_low | reactive_longest_idle | 1.000 | 0.826 | 0.541 | 25755.334 | 4272.158 | 2386.827 | 3.051 | 1.173 | 6.816 | 20668.180 | 5165.963 |
| no_safety_buffer | arrivals_low | predictive_q10 | 1.000 | 0.829 | 0.495 | 27901.415 | 5117.683 | 3026.537 | 3.153 | 1.102 | 6.765 | 20321.323 | 5099.335 |
| no_safety_buffer | arrivals_low | predictive_q20 | 1.000 | 0.841 | 0.496 | 27397.640 | 4786.598 | 2800.243 | 3.061 | 1.041 | 6.643 | 20360.367 | 4678.077 |
| no_safety_buffer | arrivals_low | predictive_q50 | 1.000 | 0.835 | 0.513 | 26851.220 | 4462.267 | 2491.471 | 2.898 | 1.112 | 6.633 | 20533.011 | 4778.415 |
| safety_buffer_5min | hpo_medium | reactive_longest_idle | 1.000 | 0.929 | 0.976 | 20062.497 | 2405.600 | 1341.103 | 3.633 | 1.459 | 8.816 | 32801.338 | 2607.682 |
| safety_buffer_5min | hpo_medium | predictive_q10 | 1.000 | 0.926 | 0.799 | 24272.496 | 2859.517 | 1678.179 | 3.847 | 1.541 | 9.010 | 32643.928 | 2749.543 |
| safety_buffer_5min | hpo_medium | predictive_q20 | 1.000 | 0.926 | 0.833 | 23564.409 | 2745.319 | 1584.600 | 3.827 | 1.459 | 9.051 | 32483.582 | 2739.732 |
| safety_buffer_5min | hpo_medium | predictive_q50 | 1.000 | 0.933 | 0.959 | 20354.295 | 2425.080 | 1350.072 | 3.571 | 1.500 | 8.714 | 32704.513 | 2472.835 |
| safety_buffer_5min | arrivals_low | reactive_longest_idle | 1.000 | 0.826 | 0.541 | 25755.334 | 4272.158 | 2386.827 | 3.051 | 1.173 | 6.816 | 20668.180 | 5165.963 |
| safety_buffer_5min | arrivals_low | predictive_q10 | 1.000 | 0.835 | 0.494 | 27684.876 | 5236.185 | 3176.233 | 3.102 | 1.071 | 6.622 | 20378.361 | 4899.848 |
| safety_buffer_5min | arrivals_low | predictive_q20 | 1.000 | 0.831 | 0.495 | 27837.764 | 5051.319 | 2976.948 | 3.143 | 1.082 | 6.745 | 20295.048 | 5053.355 |
| safety_buffer_5min | arrivals_low | predictive_q50 | 1.000 | 0.843 | 0.508 | 26527.378 | 4480.789 | 2537.328 | 2.918 | 1.061 | 6.480 | 20511.832 | 4481.766 |
| exact_runtimes | hpo_medium | reactive_longest_idle | 1.000 | 0.930 | 0.973 | 19977.953 | 2384.064 | 1344.106 | 3.663 | 1.480 | 8.704 | 32395.402 | 2514.708 |
| exact_runtimes | hpo_medium | predictive_q10 | 1.000 | 0.931 | 0.803 | 23679.550 | 2788.964 | 1654.113 | 3.612 | 1.469 | 8.714 | 32120.665 | 2473.722 |
| exact_runtimes | hpo_medium | predictive_q20 | 1.000 | 0.935 | 0.866 | 21798.852 | 2591.354 | 1503.588 | 3.510 | 1.296 | 8.653 | 31829.622 | 2334.776 |
| exact_runtimes | hpo_medium | predictive_q50 | 1.000 | 0.934 | 0.970 | 19920.997 | 2380.733 | 1328.083 | 3.551 | 1.459 | 8.551 | 32352.679 | 2349.421 |
| exact_runtimes | arrivals_low | reactive_longest_idle | 1.000 | 0.825 | 0.535 | 25372.328 | 4175.600 | 2335.866 | 3.041 | 1.184 | 6.755 | 20261.068 | 4926.401 |
| exact_runtimes | arrivals_low | predictive_q10 | 1.000 | 0.840 | 0.499 | 27392.775 | 4900.810 | 2880.426 | 3.041 | 1.031 | 6.643 | 20013.427 | 4516.897 |
| exact_runtimes | arrivals_low | predictive_q20 | 1.000 | 0.846 | 0.497 | 27135.654 | 4633.769 | 2666.321 | 2.990 | 1.010 | 6.408 | 20019.815 | 4343.092 |
| exact_runtimes | arrivals_low | predictive_q50 | 1.000 | 0.838 | 0.510 | 26588.492 | 4310.086 | 2394.519 | 2.929 | 1.122 | 6.449 | 20116.998 | 4430.245 |
| poor_runtime_guesses | hpo_medium | reactive_longest_idle | 1.000 | 0.897 | 0.967 | 23335.136 | 2704.183 | 1454.203 | 4.214 | 1.806 | 10.061 | 35938.419 | 4516.303 |
| poor_runtime_guesses | hpo_medium | predictive_q10 | 1.000 | 0.898 | 0.811 | 28003.096 | 3206.224 | 1800.070 | 4.378 | 1.724 | 10.296 | 35774.668 | 4514.861 |
| poor_runtime_guesses | hpo_medium | predictive_q20 | 1.000 | 0.902 | 0.870 | 25646.652 | 2965.870 | 1645.254 | 4.163 | 1.663 | 9.929 | 35435.644 | 4270.281 |
| poor_runtime_guesses | hpo_medium | predictive_q50 | 1.000 | 0.896 | 0.963 | 23367.579 | 2708.785 | 1451.050 | 4.184 | 1.806 | 10.092 | 35889.468 | 4501.357 |
| poor_runtime_guesses | arrivals_low | reactive_longest_idle | 1.000 | 0.785 | 0.558 | 29512.920 | 5237.451 | 2901.803 | 3.724 | 1.337 | 8.306 | 22601.277 | 8288.990 |
| poor_runtime_guesses | arrivals_low | predictive_q10 | 1.000 | 0.803 | 0.513 | 30851.868 | 5909.488 | 3436.725 | 3.510 | 1.286 | 7.878 | 22156.064 | 7630.634 |
| poor_runtime_guesses | arrivals_low | predictive_q20 | 1.000 | 0.805 | 0.516 | 30383.696 | 5656.212 | 3225.765 | 3.459 | 1.276 | 7.786 | 22066.141 | 7501.231 |
| poor_runtime_guesses | arrivals_low | predictive_q50 | 1.000 | 0.799 | 0.531 | 30176.445 | 5310.725 | 2913.977 | 3.663 | 1.224 | 7.959 | 22333.202 | 7679.602 |

## Figures

![wasted_compute.png](wasted_compute.png)

![preemptions.png](preemptions.png)

![makespan.png](makespan.png)
