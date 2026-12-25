import csv
import json
import threading
import time
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from idlegrid.agent.client import DispatcherUnavailable
from idlegrid.agent.config import AgentConfig
from idlegrid.agent.metrics import MetricsCollector
from idlegrid.agent.usage_logger import CSV_HEADER, UsageLogger, usage_lock
from idlegrid.agent.usage_uploader import UsageUploader
from idlegrid.devtools.fake_agents import FakeIdleDetector
from idlegrid.oracle import availability
from idlegrid.oracle.synthetic import APPENDIX_D_HEADER

DAY = datetime(2026, 10, 14, 10, 0, tzinfo=UTC).timestamp()


@pytest.fixture
def cfg(tmp_path):
    return AgentConfig(data_dir=tmp_path, node_id="node-1")


@pytest.fixture
def sample(cfg):
    base = MetricsCollector(cfg, FakeIdleDetector()).collect()
    known = dict(host_state="IDLE", user_inactivity_sec=300.0, on_ac_power=True, battery_percent=88.0)
    return lambda ts, **changes: replace(base, timestamp=ts, **(known | changes))


@pytest.fixture
def log(cfg):
    return UsageLogger(cfg, collector=SimpleNamespace(collect=None))


def rows(cfg, day="2026-10-14"):
    return list(csv.DictReader(open(cfg.usage_dir / f"{day}.csv", newline="", encoding="utf-8")))


def test_header_is_the_one_the_predictor_reads():
    assert CSV_HEADER == list(APPENDIX_D_HEADER)


def test_idle_threshold_matches_the_predictor(cfg):
    assert cfg.idle_threshold_sec == availability.IDLE_THRESHOLD_SEC


def test_one_file_per_utc_day_with_one_header(cfg, log, sample):
    for ts in (DAY, DAY + 15, DAY + 86400):
        log.log_sample(sample(ts))
    assert [r["ts_utc"] for r in rows(cfg)] == ["2026-10-14T10:00:00.000Z", "2026-10-14T10:00:15.000Z"]
    assert len(rows(cfg, "2026-10-15")) == 1


def test_unknown_values_are_empty_not_zero(cfg, log, sample):
    log.log_sample(sample(DAY, user_inactivity_sec=None, on_ac_power=None, battery_percent=None))
    row = rows(cfg)[0]
    assert (row["user_inactivity_sec"], row["on_ac_power"], row["battery_percent"]) == ("", "", "")


def test_only_one_logger_at_a_time(cfg, log):
    lock = usage_lock(cfg.usage_dir)
    assert lock.acquire()
    try:
        assert log.start() is False
    finally:
        lock.release()


def test_a_failed_sample_does_not_end_the_loop(cfg, sample):
    cfg.usage_interval_sec = 0.01
    readings = [None, OSError("disk full"), None]

    def collect():
        reading = readings.pop(0) if readings else None
        if reading:
            raise reading
        return sample(time.time())

    log = UsageLogger(cfg, collector=SimpleNamespace(collect=collect))
    thread = threading.Thread(target=log.start)
    thread.start()
    time.sleep(0.5)
    log.stop()
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert len(rows(cfg, f"{datetime.now(UTC):%Y-%m-%d}")) >= 2


class PretendDispatcher:
    def __init__(self):
        self.received, self.down = [], False

    def post_usage(self, batch):
        if self.down:
            raise DispatcherUnavailable("down")
        self.received += [s.ts_utc for s in batch.samples]


def test_uploader_sends_each_row_once_and_catches_up_after_an_outage(cfg, log, sample):
    dispatcher = PretendDispatcher()
    uploader = UsageUploader(cfg.usage_dir, "node-1", dispatcher)
    log.log_sample(sample(DAY))
    assert uploader.upload_pending() == 1
    assert uploader.upload_pending() == 0

    dispatcher.down = True
    log.log_sample(sample(DAY + 15))
    log.log_sample(sample(DAY + 86400))
    with pytest.raises(DispatcherUnavailable):
        uploader.upload_pending()
    dispatcher.down = False
    # A restarted agent reads the cursor from disk.
    assert UsageUploader(cfg.usage_dir, "node-1", dispatcher).upload_pending() == 2
    assert dispatcher.received == [DAY, DAY + 15, DAY + 86400]


def test_uploader_leaves_a_half_written_row_and_skips_a_broken_one(cfg, log, sample):
    dispatcher = PretendDispatcher()
    uploader = UsageUploader(cfg.usage_dir, "node-1", dispatcher)
    log.log_sample(sample(DAY))
    path = cfg.usage_dir / "2026-10-14.csv"
    text = path.read_text(encoding="utf-8")
    good_row = text.splitlines()[1]
    path.write_text(text + "garbage,row\n" + good_row[:30], encoding="utf-8")
    assert uploader.upload_pending() == 1
    assert json.loads(uploader.cursor_path.read_text())["line"] == 2
    path.write_text(text + "garbage,row\n" + good_row + "\n", encoding="utf-8")
    assert uploader.upload_pending() == 1
