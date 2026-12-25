"""Discrete-event simulator of the IdleGrid scheduler (PRD 10.4.9).

It jumps from one event to the next instead of stepping through time. The rules copy the live system:

* An owner returns (or the laptop becomes busy or loses power): the job pauses. If the laptop is idle
  again within `migrate_after_sec` the job continues; otherwise it is MIGRATED and starts from zero
  elsewhere.
* A laptop vanishes (sleep, network): after `offline_after_sec + lost_grace_sec` the job is LOST and
  starts from zero elsewhere. If the laptop is available again before that, the job continues.

Which job goes where is decided by the real policies in `idlegrid.dispatcher.policies`.

Simplifications: starting a job and moving its files takes no time, and a laptop whose owner returned
is assumed to stay reachable (the recorded sessions do not say whether it was switched off later).
"""

from __future__ import annotations

import heapq
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import IntEnum
from typing import Protocol

from idlegrid.common.models import AttemptStatus, IdlePrediction
from idlegrid.dispatcher.policies import Policy, SchedJob, SchedNode
from idlegrid.oracle.availability import EndReason, Session, elapsed_idle
from idlegrid.sim.traces import REFRESH_SEC, NodeTrace
from idlegrid.sim.workload import SimJob, Workload


@dataclass(frozen=True)
class EngineConfig:
    """The [scheduler] values of dispatcher.toml (PRD Appendix E.1)."""

    migrate_after_sec: float = 300.0
    offline_after_sec: float = 15.0
    lost_grace_sec: float = 60.0
    requeue_boost_lost: int = 5
    requeue_boost_migrated: int = 10


class PredictionSource(Protocol):
    def lookup(self, session: Session, now: float) -> IdlePrediction | None: ...


class Event(IntEnum):
    """Events at the same moment are handled in this order."""

    ATTEMPT_FINISH = 0
    AVAIL_END = 1
    AVAIL_START = 2
    MIGRATE_TIMER = 3
    LOST_TIMER = 4
    JOB_ARRIVAL = 5
    TICK = 6  # nothing happened, but predictions and waiting times have changed


@dataclass
class Attempt:
    """One try at running a job on one laptop."""

    job_id: str
    node_id: str
    assigned_at: float
    work_sec: float  # active seconds this laptop needs for the whole job
    status: AttemptStatus = AttemptStatus.RUNNING
    active_seconds: float = 0.0
    pause_count: int = 0
    ended_at: float | None = None
    resumed_at: float = 0.0
    interruptions: int = 0  # lets us ignore timers that belong to an earlier interruption


@dataclass
class JobState:
    job: SimJob
    created_at: float
    queued_at: float
    priority: int = 0
    first_assigned_at: float | None = None
    finished_at: float | None = None


@dataclass
class _Node:
    trace: NodeTrace
    session: Session | None = None  # the current idle session, None while in use
    attempt: Attempt | None = None


@dataclass
class SimResult:
    jobs: list[JobState]
    attempts: list[Attempt]
    started_at: float
    ended_at: float
    available_sec: float  # summed over all laptops, from start to end
    n_jobs_submitted: int


class Simulator:
    def __init__(
        self,
        traces: Iterable[NodeTrace],
        workload: Workload,
        policy: Policy,
        predictions: PredictionSource,
        start: float,
        end: float,
        config: EngineConfig | None = None,
    ):
        self.config = config or EngineConfig()
        self.policy = policy
        self.predictions = predictions
        self.workload = workload
        self.start, self.end = start, end
        self.now = start
        self.nodes = {trace.node_id: _Node(trace) for trace in traces}
        self.jobs: dict[str, JobState] = {}
        self.queue: dict[str, JobState] = {}
        self.attempts: list[Attempt] = []
        self.finished = 0
        self._waiting = list(reversed(workload.jobs))  # HPO trials that are not created yet
        self._heap: list[tuple[float, int, int, object]] = []
        self._count = 0
        self._next_tick: float | None = None

    def run(self) -> SimResult:
        """Simulate until every job is done, or until `end`."""
        for node in self.nodes.values():
            for session in node.trace.sessions:
                if session.end > self.start and session.start < self.end:
                    self._push(max(session.start, self.start), Event.AVAIL_START, session)
                    self._push(session.end, Event.AVAIL_END, session)
        if self.workload.max_parallel is None:
            for job in self.workload.jobs:
                self._push(job.submit_at, Event.JOB_ARRIVAL, job)
        else:
            for _ in range(self.workload.max_parallel):
                self._create_next_trial(self.workload.jobs[0].submit_at)

        handlers = {
            Event.ATTEMPT_FINISH: self._on_finish,
            Event.AVAIL_END: self._on_available_end,
            Event.AVAIL_START: self._on_available_start,
            Event.MIGRATE_TIMER: self._on_migrate_timer,
            Event.LOST_TIMER: self._on_lost_timer,
            Event.JOB_ARRIVAL: self._on_arrival,
            Event.TICK: self._on_tick,
        }
        while self._heap and self.finished < len(self.workload.jobs):
            if self._heap[0][0] > self.end:
                break
            self.now, kind, _, subject = heapq.heappop(self._heap)
            handlers[Event(kind)](subject)
            # Handle everything that happens at this same moment before assigning jobs.
            if not self._heap or self._heap[0][0] > self.now:
                self._schedule()
        if self.finished < len(self.workload.jobs):
            self.now = self.end  # out of time
        for attempt in self.attempts:  # still running when the simulation stops
            if attempt.status == AttemptStatus.RUNNING:
                attempt.active_seconds += self.now - attempt.resumed_at
        return SimResult(
            jobs=list(self.jobs.values()),
            attempts=self.attempts,
            started_at=self.start,
            ended_at=self.now,
            available_sec=sum(
                max(0.0, min(s.end, self.now) - max(s.start, self.start))
                for node in self.nodes.values()
                for s in node.trace.sessions
            ),
            n_jobs_submitted=len(self.workload.jobs),
        )

    # ───────────────────────── Events ─────────────────────────
    def _push(self, at: float, kind: Event, subject: object) -> None:
        self._count += 1  # breaks ties, so the order never depends on comparing subjects
        heapq.heappush(self._heap, (at, int(kind), self._count, subject))

    def _create_next_trial(self, at: float) -> None:
        if self._waiting:
            self._push(at, Event.JOB_ARRIVAL, self._waiting.pop())

    def _on_arrival(self, job: SimJob) -> None:
        state = JobState(job, created_at=self.now, queued_at=self.now)
        self.jobs[job.job_id] = self.queue[job.job_id] = state

    def _on_tick(self, _: object) -> None:
        self._next_tick = None

    def _on_available_start(self, session: Session) -> None:
        node = self.nodes[session.node_id]
        node.session = session
        if node.attempt:
            self._resume(node.attempt)

    def _on_available_end(self, session: Session) -> None:
        node = self.nodes[session.node_id]
        node.session = None
        attempt = node.attempt
        if attempt is None:
            return
        attempt.active_seconds += self.now - attempt.resumed_at
        attempt.status = AttemptStatus.PAUSED
        attempt.interruptions += 1
        timer = (attempt, attempt.interruptions)
        if session.end_reason == EndReason.GAP:
            wait = self.config.offline_after_sec + self.config.lost_grace_sec
            self._push(self.now + wait, Event.LOST_TIMER, timer)
        else:
            attempt.pause_count += 1
            self._push(self.now + self.config.migrate_after_sec, Event.MIGRATE_TIMER, timer)

    def _on_finish(self, subject: tuple[Attempt, int]) -> None:
        attempt, interruptions = subject
        if attempt.status != AttemptStatus.RUNNING or attempt.interruptions != interruptions:
            return  # it was interrupted after this finish time had been planned
        attempt.active_seconds = attempt.work_sec
        self._end_attempt(attempt, AttemptStatus.COMPLETED)
        self.jobs[attempt.job_id].finished_at = self.now
        self.finished += 1
        if self.workload.max_parallel is not None:
            self._create_next_trial(self.now)

    def _on_migrate_timer(self, subject: tuple[Attempt, int]) -> None:
        self._give_up(*subject, AttemptStatus.MIGRATED, self.config.requeue_boost_migrated)

    def _on_lost_timer(self, subject: tuple[Attempt, int]) -> None:
        self._give_up(*subject, AttemptStatus.LOST, self.config.requeue_boost_lost)

    # ───────────────────────── Attempts ─────────────────────────
    def _resume(self, attempt: Attempt) -> None:
        attempt.status = AttemptStatus.RUNNING
        attempt.resumed_at = self.now
        left = attempt.work_sec - attempt.active_seconds
        self._push(self.now + left, Event.ATTEMPT_FINISH, (attempt, attempt.interruptions))

    def _end_attempt(self, attempt: Attempt, status: AttemptStatus) -> None:
        attempt.status = status
        attempt.ended_at = self.now
        self.nodes[attempt.node_id].attempt = None

    def _give_up(self, attempt: Attempt, interruptions: int, status: AttemptStatus, boost: int) -> None:
        if attempt.status != AttemptStatus.PAUSED or attempt.interruptions != interruptions:
            return  # it continued in the meantime
        self._end_attempt(attempt, status)
        state = self.jobs[attempt.job_id]
        state.priority += boost
        state.queued_at = self.now
        self.queue[attempt.job_id] = state

    # ───────────────────────── Scheduling ─────────────────────────
    def _schedule(self) -> None:
        free = [n for n in self.nodes.values() if n.session is not None and n.attempt is None]
        if not self.queue or not free:
            return
        sched_jobs = [
            SchedJob(
                job_id, s.priority, s.queued_at, s.job.est_runtime_sec, s.job.ram_required_mb, s.job.kind
            )
            for job_id, s in self.queue.items()
        ]
        sched_nodes = [
            SchedNode(
                n.trace.node_id,
                n.trace.perf_score,
                elapsed_idle(n.session.start, self.now),
                n.trace.ram_available_mb,
                n.trace.input_precision,
            )
            for n in free
        ]
        predictions: Mapping[str, IdlePrediction | None] = {
            n.trace.node_id: self.predictions.lookup(n.session, self.now) for n in free
        }
        plan = self.policy.assign(sched_jobs, sched_nodes, predictions, self.now)
        for assignment in plan:
            state = self.queue.pop(assignment.job_id)
            node = self.nodes[assignment.node_id]
            attempt = Attempt(
                job_id=assignment.job_id,
                node_id=assignment.node_id,
                assigned_at=self.now,
                work_sec=state.job.true_runtime_sec / node.trace.perf_score,
            )
            if state.first_assigned_at is None:
                state.first_assigned_at = self.now
            node.attempt = attempt
            self.attempts.append(attempt)
            self._resume(attempt)
        if self.queue and len(plan) < len(free) and self._next_tick is None:
            # The policy chose to wait. Ask again when the next predictions are in.
            self._next_tick = self.now + REFRESH_SEC
            self._push(self._next_tick, Event.TICK, None)
