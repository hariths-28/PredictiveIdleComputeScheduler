import csv
import tempfile
import unittest
from pathlib import Path

from idlegrid.agent.config import NodeConfig
from idlegrid.agent.usage_logger import CSV_HEADER, IDLE_THRESHOLD_SEC, UsageLogger, host_state
from idlegrid.oracle import availability
from idlegrid.oracle.synthetic import APPENDIX_D_HEADER, read_usage_csv

DAY_START = 1791936000.0  # 2026-10-14T00:00:00Z


def sample(ts, inactivity=300.0, cpu=5.0, on_ac=True, battery=88.0):
    return {
        "timestamp": ts,
        "metrics": {
            "cpu_usage_percent": cpu,
            "ram_usage_percent": 40.0,
            "user_inactivity_sec": inactivity,
            "input_method": "none" if inactivity is None else "win32_getlastinputinfo",
            "input_precision": "NONE" if inactivity is None else "PRECISE",
            "on_ac_power": on_ac,
            "battery_percent": battery,
        },
    }


class TestUsageLogger(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.usage_dir = Path(temp_dir.name) / "usage"
        self.logger = UsageLogger(NodeConfig(node_id="node-0123456789ab"), usage_dir=self.usage_dir)

    def rows(self, day="2026-10-14"):
        with open(self.usage_dir / f"{day}.csv", newline="", encoding="utf-8") as f:
            return list(csv.reader(f))

    def test_header_is_appendix_d(self):
        self.assertEqual(CSV_HEADER, APPENDIX_D_HEADER)

    def test_thresholds_match_the_oracle(self):
        self.assertEqual(IDLE_THRESHOLD_SEC, availability.IDLE_THRESHOLD_SEC)

    def test_live_snapshot_is_written(self):
        row = self.logger.log_snapshot()
        rows = self.rows(row["ts_utc"][:10])
        self.assertEqual(rows[0], CSV_HEADER)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1][2], "node-0123456789ab")

    def test_header_once_and_one_file_per_utc_day(self):
        for ts in (DAY_START - 15, DAY_START, DAY_START + 15):
            self.logger.log_snapshot(sample(ts))
        self.assertEqual(len(self.rows("2026-10-13")), 2)
        self.assertEqual(len(self.rows("2026-10-14")), 3)
        self.assertEqual(self.rows()[1][0], "2026-10-14T00:00:00.000Z")

    def test_unreadable_values_are_empty_not_zero(self):
        self.logger.log_snapshot(sample(DAY_START, inactivity=None, on_ac=None, battery=None))
        row = dict(zip(*self.rows()))
        self.assertEqual(row["user_inactivity_sec"], "")
        self.assertEqual(row["on_ac_power"], "")
        self.assertEqual(row["battery_percent"], "")
        self.assertEqual(row["host_state"], "UNKNOWN")

    def test_host_state_rules(self):
        self.assertEqual(host_state(119.9, 5.0, 40.0), "ACTIVE")
        self.assertEqual(host_state(120.0, 5.0, 40.0), "IDLE")
        self.assertEqual(host_state(500.0, 41.0, 40.0), "BUSY")
        self.assertEqual(host_state(500.0, 5.0, 93.0), "BUSY")

    def test_oracle_can_read_and_sessionize_the_log(self):
        for i in range(8):
            self.logger.log_snapshot(sample(DAY_START + 15 * i, inactivity=120.0 + 15 * i))
        self.logger.log_snapshot(sample(DAY_START + 120, inactivity=5.0))

        samples = read_usage_csv(self.usage_dir / "2026-10-14.csv")
        sessions = availability.sessionize(samples)
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0].end_reason, availability.EndReason.ACTIVE)
        self.assertAlmostEqual(sessions[0].duration_sec, 115.0)

    def test_loop_survives_a_failed_sample(self):
        calls = []

        def flaky(metrics_data=None):
            calls.append(1)
            if len(calls) == 1:
                raise OSError("disk full")
            self.logger.stop()
            return {"host_state": "IDLE", "user_inactivity_sec": 1.0, "input_method": "none"}

        self.logger.log_interval = 0.01
        self.logger.log_snapshot = flaky
        self.logger.start()
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
