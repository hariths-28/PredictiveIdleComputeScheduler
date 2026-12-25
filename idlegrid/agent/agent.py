import time
import logging
import signal
from idlegrid.agent.config import NodeConfig
from idlegrid.agent.metrics import MetricsCollector
from idlegrid.agent.client import HeartbeatSender
from idlegrid.agent.killswitch import KillSwitch
from idlegrid.agent.usage_logger import USAGE_INTERVAL_SEC, UsageLogger


class NodeAgent:
    def __init__(self, config: NodeConfig):
        self.config = config
        self.logger = logging.getLogger("NodeAgent")
        self.collector = MetricsCollector(config)
        self.sender = HeartbeatSender(config)
        self.kill_switch = KillSwitch(default_action=config.preemption_action)
        # Off unless usage_dir is set, so it never doubles the rows of a separate `log-only` process.
        self.usage_logger = UsageLogger(config, collector=self.collector) if config.usage_dir else None
        self._running = False

    def register_job(self, pid: int, job_id: str = None) -> bool:
        """Puts a running process under the kill switch."""
        return self.kill_switch.register_job(pid, job_id)

    def unregister_job(self, pid: int):
        """Removes a process from the kill switch when its job finishes."""
        self.kill_switch.unregister_job(pid)

    def start(self):
        """Starts the Node Agent main monitoring, kill switch and heartbeat loop."""
        self._running = True
        self.logger.info(f"Node Agent starting... Node ID: {self.config.node_id}")
        self.logger.info(f"Dispatcher URL: {self.config.dispatcher_url}")
        self.logger.info(f"Heartbeat Interval: {self.config.heartbeat_interval}s")

        # Register signal handlers for graceful shutdown
        signal.signal(signal.SIGINT, self._handle_shutdown)
        signal.signal(signal.SIGTERM, self._handle_shutdown)

        count = 0
        next_usage_row = 0.0
        while self._running:
            try:
                metrics_data = self.collector.collect()
                state = metrics_data["state"]
                inactivity_sec = metrics_data["metrics"]["user_inactivity_sec"]
                count += 1

                # The owner comes first: act on running jobs before any disk or network work.
                self.kill_switch.on_state_update(state, inactivity_sec)

                self.logger.info(
                    f"[{count}] State: {state} | CPU: {metrics_data['metrics']['cpu_usage_percent']}% | "
                    f"RAM: {metrics_data['metrics']['ram_usage_percent']}% | "
                    f"Inactivity: {inactivity_sec}s | Jobs guarded: {len(self.kill_switch.monitored_jobs)}"
                )

                if self.usage_logger and time.monotonic() >= next_usage_row:
                    next_usage_row = time.monotonic() + USAGE_INTERVAL_SEC
                    try:
                        self.usage_logger.log_snapshot(metrics_data)
                    except OSError as e:
                        self.logger.error(f"Could not log this usage sample: {e}")

                success = self.sender.send_heartbeat(metrics_data)
                if not success:
                    self.logger.warning("Heartbeat delivery unacknowledged. Will retry next interval.")

            except Exception as e:
                self.logger.error(f"Unexpected error in agent loop: {e}", exc_info=True)

            # Sleep in 0.5s increments to respond promptly to shutdown signals
            sleep_ticks = int(self.config.heartbeat_interval * 2)
            for _ in range(sleep_ticks):
                if not self._running:
                    break
                time.sleep(0.5)

        self.logger.info("Node Agent stopped gracefully.")

    def stop(self):
        """Stops the Node Agent loop."""
        self._running = False

    def _handle_shutdown(self, signum, frame):
        self.logger.info("Received termination signal. Shutting down Node Agent...")
        self.stop()
