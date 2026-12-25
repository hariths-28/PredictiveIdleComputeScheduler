import unittest
from unittest.mock import patch

from idlegrid.agent import metrics as metrics_module
from idlegrid.agent.config import NodeConfig
from idlegrid.agent.metrics import MetricsCollector


class TestMetricsCollector(unittest.TestCase):
    def setUp(self):
        self.config = NodeConfig(
            cpu_idle_threshold=20.0, ram_idle_threshold=80.0, user_inactivity_threshold_sec=180
        )
        self.collector = MetricsCollector(self.config)

    def test_collect_returns_valid_dict(self):
        data = self.collector.collect()
        self.assertIn("timestamp", data)
        self.assertIn("hostname", data)
        self.assertIn("os", data)
        self.assertIn("state", data)
        self.assertIn("metrics", data)

        metrics = data["metrics"]
        self.assertIn("cpu_usage_percent", metrics)
        self.assertIn("ram_usage_percent", metrics)
        self.assertIn("ram_available_mb", metrics)
        self.assertIn("user_inactivity_sec", metrics)
        # Fields the usage CSV is built from
        self.assertIn("input_method", metrics)
        self.assertIn("input_precision", metrics)
        self.assertIn("on_ac_power", metrics)
        self.assertIn("battery_percent", metrics)

    def test_determine_node_state_idle(self):
        # Low CPU (5%), Low RAM (30%), Inactivity > threshold (200s)
        state = self.collector.determine_node_state(cpu_usage=5.0, ram_usage=30.0, inactivity_sec=200.0)
        self.assertEqual(state, "IDLE")

    def test_determine_node_state_busy_high_cpu(self):
        # High CPU (85%), Low RAM (30%), Inactivity > threshold (200s)
        state = self.collector.determine_node_state(cpu_usage=85.0, ram_usage=30.0, inactivity_sec=200.0)
        self.assertEqual(state, "BUSY")

    def test_determine_node_state_busy_high_ram(self):
        # Low CPU (10%), High RAM (90%), Inactivity > threshold (200s)
        state = self.collector.determine_node_state(cpu_usage=10.0, ram_usage=90.0, inactivity_sec=200.0)
        self.assertEqual(state, "BUSY")

    def test_determine_node_state_user_active(self):
        # Inactivity (10s) < threshold (180s), on every OS
        state = self.collector.determine_node_state(cpu_usage=5.0, ram_usage=30.0, inactivity_sec=10.0)
        self.assertEqual(state, "USER_ACTIVE")

    def test_determine_node_state_unreadable_input(self):
        # Unreadable input must not look like an active owner or an idle laptop
        state = self.collector.determine_node_state(cpu_usage=5.0, ram_usage=30.0, inactivity_sec=None)
        self.assertEqual(state, "UNKNOWN")


class TestReadUserInactivity(unittest.TestCase):
    def read(self, platform, output=None, error=None, session="x11"):
        with (
            patch.object(metrics_module.sys, "platform", platform),
            patch.dict(metrics_module.os.environ, {"XDG_SESSION_TYPE": session}),
            patch.object(metrics_module.subprocess, "check_output", return_value=output, side_effect=error),
        ):
            return metrics_module.read_user_inactivity()

    def test_macos_reads_nanoseconds(self):
        output = b'  | |   "HIDParameters" = {"x"=1}\n  | |   "HIDIdleTime" = 12500000000\n'
        self.assertEqual(self.read("darwin", output), (12.5, "macos_ioreg", "PRECISE"))

    def test_linux_x11_reads_milliseconds(self):
        self.assertEqual(self.read("linux", b"4200\n"), (4.2, "x11_xprintidle", "PRECISE"))

    def test_linux_without_xprintidle_is_unreadable(self):
        self.assertEqual(self.read("linux", error=FileNotFoundError()), metrics_module.UNREADABLE)

    def test_wayland_is_unreadable(self):
        self.assertEqual(self.read("linux", b"4200\n", session="wayland"), metrics_module.UNREADABLE)


if __name__ == "__main__":
    unittest.main()
