# Laptop usage

> **SYNTHETIC DATA.** These numbers come from generated laptops, not real ones. They show that the pipeline works. They say nothing about how well idle time can be predicted in reality, and must not be reported as findings.

`logged` is the share of time with samples (the rest: off, asleep, or logger not running). `available` is the share of time in which a job could have run.

| laptop | system | days | logged | available | sessions | median_min | p90_min | ended_by_owner | ended_by_sleep |
|---|---|---|---|---|---|---|---|---|---|
| node-91b72265b1f5 | windows | 62.00 | 0.78 | 0.37 | 658 | 36.25 | 112.00 | 0.35 | 0.14 |
| node-cd61d8f16adf | darwin | 61.93 | 0.79 | 0.41 | 622 | 41.32 | 122.37 | 0.31 | 0.15 |
| node-1027c386bbc4 | linux | 62.00 | 0.74 | 0.39 | 586 | 41.35 | 129.62 | 0.29 | 0.13 |
| node-1e2f414c343c | linux | 61.97 | 0.76 | 0.37 | 586 | 40.01 | 127.05 | 0.37 | 0.16 |
| node-c2ce7ed4d57b | linux | 62.00 | 0.77 | 0.35 | 634 | 37.88 | 108.18 | 0.38 | 0.17 |

## Idle sessions by weekday

| weekday | sessions | median_min | mean_min |
|---|---|---|---|
| Mon | 445 | 40.1 | 55.9 |
| Tue | 452 | 38.3 | 54.4 |
| Wed | 408 | 43.8 | 57.2 |
| Thu | 439 | 41.2 | 56.4 |
| Fri | 504 | 37.0 | 53.3 |
| Sat | 431 | 37.9 | 51.7 |
| Sun | 407 | 39.1 | 54.0 |

## Idle sessions by the hour they started

| hour | sessions | median_min | mean_min |
|---|---|---|---|
| 00:00 | 185 | 58.2 | 74.2 |
| 01:00 | 97 | 52.0 | 77.8 |
| 02:00 | 110 | 48.0 | 70.6 |
| 03:00 | 106 | 59.9 | 73.7 |
| 04:00 | 110 | 58.5 | 83.8 |
| 05:00 | 137 | 60.5 | 79.5 |
| 06:00 | 115 | 59.3 | 70.1 |
| 07:00 | 111 | 56.5 | 69.0 |
| 08:00 | 98 | 42.6 | 57.0 |
| 09:00 | 130 | 44.6 | 49.9 |
| 10:00 | 141 | 38.7 | 45.0 |
| 11:00 | 174 | 37.7 | 49.9 |
| 12:00 | 180 | 31.4 | 45.0 |
| 13:00 | 154 | 34.8 | 43.8 |
| 14:00 | 165 | 39.2 | 50.5 |
| 15:00 | 161 | 37.9 | 47.4 |
| 16:00 | 167 | 34.0 | 40.6 |
| 17:00 | 171 | 32.5 | 40.1 |
| 18:00 | 155 | 32.1 | 38.7 |
| 19:00 | 93 | 23.5 | 27.3 |
| 20:00 | 68 | 24.8 | 26.8 |
| 21:00 | 52 | 30.4 | 32.5 |
| 22:00 | 51 | 25.3 | 34.8 |
| 23:00 | 155 | 44.2 | 68.2 |
