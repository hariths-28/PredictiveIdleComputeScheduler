"""How fast is this laptop, compared with the reference laptop (score 1.0)? (PRD 10.1.6)"""

from __future__ import annotations

import statistics
import time

# Loops per second on the reference laptop.
# TODO(H-P1): replace with the coordinator laptop's own number, printed by `idlegrid-agent benchmark`.
# Until then, scores are only right relative to each other.
REFERENCE_RATE = 2000.0


def measure_rate(duration_sec: float = 1.5) -> float:
    """Rounds per second of a fixed piece of pure-Python arithmetic, on one core."""
    rounds = 0
    started = time.perf_counter()
    while (elapsed := time.perf_counter() - started) < duration_sec:
        sum(i * i for i in range(10_000))
        rounds += 1
    return rounds / elapsed


def measure_perf_score(duration_sec: float = 1.5, runs: int = 3) -> float:
    rate = statistics.median(measure_rate(duration_sec) for _ in range(runs))
    return round(rate / REFERENCE_RATE, 3)
