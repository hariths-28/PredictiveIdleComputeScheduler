"""gridctl: use the grid from the command line (PRD 10.5.5).

Exit codes: 0 = ok, 1 = wrong usage, 2 = the coordinator refused, 3 = the coordinator can't be reached.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from idlegrid.cli.client import CliError, GridClient
from idlegrid.cli.config import load_client_config, save_client_config
from idlegrid.common.models import StudySpec
from idlegrid.common.paths import EXAMPLE_JOBS_DIR
from idlegrid.executor.runner import JobRunner
from idlegrid.packager.bundle import JobPackager, ResultUnpackager

if sys.platform == "win32":  # the default Windows code page can't print the symbols below
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

console = Console(legacy_windows=False)
FINISHED = {"COMPLETED", "FAILED", "CANCELLED", "TIMED_OUT"}
FOLLOW_INTERVAL_SEC = 1.0


def format_status(status) -> Text:
    status_str = str(getattr(status, "value", status)).upper()
    if status_str in ("COMPLETED", "SUCCESS"):
        return Text(f"● {status_str}", style="bold green")
    elif status_str in ("RUNNING", "RESUMING"):
        return Text(f"⚡ {status_str}", style="bold cyan")
    elif status_str in ("PAUSED", "PREEMPTED"):
        return Text(f"⏸ {status_str}", style="bold yellow")
    elif status_str in ("QUEUED", "ASSIGNED"):
        return Text(f"⏳ {status_str}", style="bold blue")
    elif status_str == "TIMED_OUT":
        return Text(f"⏰ {status_str}", style="bold red")
    elif status_str in ("FAILED", "ERROR"):
        return Text(f"✖ {status_str}", style="bold red")
    elif status_str in ("CANCELLED",):
        return Text(f"⊘ {status_str}", style="bold magenta")
    return Text(status_str, style="white")


def format_node_status(status) -> Text:
    status_str = str(getattr(status, "value", status)).upper()
    if status_str == "IDLE_SAFE":
        return Text("🟢 IDLE (SAFE)", style="bold green")
    elif status_str == "IDLE_RISKY":
        return Text("🟡 IDLE (RISKY)", style="bold yellow")
    elif status_str == "HOST_ACTIVE":
        return Text("🔴 HOST ACTIVE", style="bold red")
    elif status_str == "RUNNING_JOB":
        return Text("⚡ RUNNING JOB", style="bold cyan")
    elif status_str == "HOST_BUSY":
        return Text("🟠 HOST BUSY", style="bold yellow")
    elif status_str == "DRAINING":
        return Text("🔶 DRAINING", style="bold yellow")
    elif status_str == "UNSCHEDULABLE":
        return Text("⛔ UNSCHEDULABLE", style="bold red")
    return Text(f"⚪ {status_str}", style="dim")


# ── Output helpers ──
def duration(seconds: float | None) -> str:
    if seconds is None:
        return "-"
    minutes, rest = divmod(round(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours} h {minutes} min"
    return f"{minutes} min {rest} s" if minutes else f"{seconds:.1f} s"


def clock(timestamp: float | None) -> str:
    return datetime.fromtimestamp(timestamp).strftime("%d %b %H:%M:%S") if timestamp else "-"


def cell(value) -> str:
    """Text from the server, shown as it is and never read as colour markup."""
    return "-" if value in (None, "") else escape(str(value))


def show(args, data, render) -> None:
    """Prints the raw data with --json, or a table for people."""
    if args.json:
        print(json.dumps(data, indent=2))
    else:
        console.print(render(data))


def make_table(title: str, *columns: str) -> Table:
    table = Table(title=title, border_style="cyan")
    for column in columns:
        table.add_column(column)
    return table


def properties(title: str, rows: list[tuple]) -> Table:
    table = Table(title=title, border_style="cyan", show_header=False)
    table.add_column(style="bold")
    table.add_column()
    for name, value in rows:
        table.add_row(name, value if isinstance(value, Text) else cell(value))
    return table


def connect(args) -> GridClient:
    return GridClient(load_client_config(url=args.url, token=args.token))


# ── Login ──
def login_cmd(args) -> None:
    cfg = load_client_config(url=args.url, token=args.token)
    user = GridClient(cfg).get("/me")
    path = save_client_config(cfg)
    console.print(f"Logged in to {cfg.url} as [bold]{cell(user['display_name'])}[/]. Saved in {path}")


# ── Jobs ──
def package(given, script: Path, **options) -> bytes:
    if not script.is_file():
        raise CliError(f"There is no file {script}", 1)
    try:
        return JobPackager.create_bundle(
            script, extra_files=given.data, job_name=given.name, ram_required_mb=given.ram, **options
        )
    except FileNotFoundError as e:
        raise CliError(str(e), 1) from e


def submit_cmd(args) -> int:
    bundle = package(
        args,
        Path(args.script),
        args=args.job_args,
        requirements_file=args.requirements,
        timeout_seconds=args.timeout,
        estimated_runtime_sec=args.estimated_runtime,
    )
    if args.local:
        return run_locally(args, bundle)
    client = connect(args)
    job = client.upload("/jobs", bundle)
    if args.json:
        print(json.dumps(job, indent=2))
    else:
        console.print(f"Submitted [bold]{cell(job['job_name'])}[/] as [cyan]{job['job_id']}[/]")
    if args.follow:
        return follow(client, job["job_id"], quiet=args.json)
    if not args.json:
        console.print(f"[dim]Watch it with: gridctl logs {job['job_id']} --follow[/]")
    return 0


def run_locally(args, bundle: bytes) -> int:
    runner = JobRunner(log_callback=(lambda stream, text: sys.stdout.write(text)) if args.follow else None)
    result = runner.run_sync(bundle_source=bundle)
    show(
        args,
        result.model_dump(mode="json"),
        lambda r: properties(
            "Local run",
            [
                ("Status", format_status(r["status"])),
                ("Exit code", r["exit_code"]),
                ("Time", duration(r["metrics"]["duration_seconds"])),
                ("Peak memory", f"{r['metrics']['peak_ram_mb']:.0f} MB"),
                ("Files", str(runner.workspace_dir / "output")),
            ],
        ),
    )
    return 0 if result.exit_code == 0 else 2


def follow(client: GridClient, job_id: str, quiet: bool = False) -> int:
    """Prints new log text until the job has finished. Keeps trying if the connection drops."""
    offset = 0
    while True:
        try:
            chunk = client.get(f"/jobs/{job_id}/logs", offset=offset)
        except CliError as e:
            if e.exit_code != 3:
                raise
            console.print("[dim]Connection lost, trying again...[/]")
            time.sleep(3 * FOLLOW_INTERVAL_SEC)
            continue
        if not quiet:
            sys.stdout.write(chunk["text"])
            sys.stdout.flush()
        offset = chunk["next_offset"]
        if chunk["complete"]:
            break
        if not chunk["text"]:
            time.sleep(FOLLOW_INTERVAL_SEC)
    status = client.get(f"/jobs/{job_id}")["status"]
    if not quiet:
        console.print(Text("Finished: ").append(format_status(status)))
    return 0 if status == "COMPLETED" else 2


def jobs_cmd(args) -> None:
    client = connect(args)
    user = client.get("/me")["user_id"] if args.mine else None
    jobs = client.get("/jobs", status=args.status, study=args.study, user=user, limit=args.limit)

    def render(jobs):
        table = make_table(
            "Jobs", "Job", "Name", "Status", "Laptop", "Submitted", "Work", "Attempts", "Lost work"
        )
        for j in jobs:
            table.add_row(
                j["job_id"], cell(j["job_name"]), format_status(j["status"]), cell(j["assigned_hostname"]),
                clock(j["created_at"]), duration(j["active_seconds"]), str(j["attempts_count"]),
                duration(j["wasted_seconds"]),
            )  # fmt: skip
        return table

    show(args, jobs, render)


def status_cmd(args) -> None:
    job = connect(args).get(f"/jobs/{args.job_id}")
    show(args, job, render_job)
    if args.json or not job["attempts"]:
        return
    table = make_table(
        "Attempts", "#", "Laptop", "Status", "Assigned", "Work", "Pauses", "Paused for", "Ended because"
    )
    for a in job["attempts"]:
        table.add_row(
            str(a["attempt_no"]), cell(a["hostname"]), format_status(a["status"]), clock(a["assigned_at"]),
            duration(a["active_seconds"]), str(a["pause_count"]), duration(a["total_pause_duration_sec"]),
            cell(a["end_reason"]),
        )  # fmt: skip
    console.print(table)


def render_job(job: dict) -> Table:
    return properties(
        f"Job {job['job_id']}",
        [
            ("Name", job["job_name"]),
            ("Status", format_status(job["status"])),
            ("Laptop", job["assigned_hostname"]),
            ("Submitted", clock(job["created_at"])),
            ("Since then", duration(job["duration_seconds"])),
            ("Pauses", job["pause_count"]),
            ("Lost work", duration(job["wasted_seconds"])),
            ("Peak memory", f"{job['peak_ram_mb']:.0f} MB"),
            ("Exit code", job["exit_code"]),
            ("Error", job["error_message"]),
            ("Files", ", ".join(job["artifact_files"])),
        ],
    )


def logs_cmd(args) -> int:
    client = connect(args)
    if args.follow:
        return follow(client, args.job_id)
    offset = 0
    while True:
        chunk = client.get(f"/jobs/{args.job_id}/logs", offset=offset)
        sys.stdout.write(chunk["text"])
        if not chunk["text"]:
            return 0
        offset = chunk["next_offset"]


def download_cmd(args) -> None:
    client = connect(args)
    bundle = client.download(f"/jobs/{args.job_id}/result")
    target = Path(args.output or Path(client.cfg.default_output_dir) / args.job_id)
    result = ResultUnpackager.extract_result_bundle(bundle, target)
    if args.json:
        print(json.dumps({"folder": str(target.resolve()), "files": result.artifact_files}))
    else:
        console.print(f"{len(result.artifact_files)} files saved in {target.resolve()}")


def cancel_cmd(args) -> None:
    show(args, connect(args).post(f"/jobs/{args.job_id}/cancel"), render_job)


# ── Laptops ──
def window(node: dict) -> str:
    """The predicted idle time left: a careful guess (20th percentile) and a typical one (median)."""
    p = node["prediction"]
    if p is None or p["method"] == "none":
        return "-"
    return f"{p['q20_sec'] / 60:.0f} to {p['q50_sec'] / 60:.0f} min"


def power(node: dict) -> str:
    info = node["power"] or {}
    battery = f" {info['battery_percent']:.0f}%" if info.get("battery_percent") is not None else ""
    return {True: "plugged in", False: "battery", None: "-"}[info.get("on_ac_power")] + battery


def render_nodes(nodes: list[dict]) -> Table:
    table = make_table(
        "Laptops",
        "ID",
        "Laptop",
        "Owner",
        "System",
        "Status",
        "Owner state",
        "Power",
        "Speed",
        "Idle for",
        "Job",
    )
    for n in nodes:
        table.add_row(
            n["node_id"], cell(n["hostname"]), cell(n["owner_name"]), cell(n["os"]),
            format_node_status(n["status"]), cell(n["host_state"]), power(n),
            f"{n['perf_score']:.2f}" if n["perf_score"] else "-", window(n), cell(n["current_job_id"]),
        )  # fmt: skip
    return table


def nodes_cmd(args) -> None:
    show(args, connect(args).get("/nodes"), render_nodes)


# ── Tuning ──
def hpo_create_cmd(args) -> int:
    script = Path(args.objective)
    space = Path(args.space)
    if not space.is_file():
        raise CliError(f"There is no file {space}", 1)
    try:
        spec = StudySpec(
            name=args.name or script.stem,
            direction=args.direction,
            search_space=json.loads(space.read_text(encoding="utf-8")),
            n_trials=args.n_trials,
            max_parallel=args.parallel,
            trial_timeout_sec=args.trial_timeout,
            estimated_trial_runtime_sec=args.estimated_trial_runtime,
            seed=args.seed,
            objective_module=script.stem,
        )
    except ValueError as e:
        raise CliError(f"This study makes no sense: {e}", 1) from e
    bundle = package(args, script)
    study = connect(args).upload("/hpo/studies", bundle, spec=spec.model_dump_json())
    show(args, study, render_study)
    return 0


def render_study(study: dict) -> Table:
    speedup = study["speedup_estimate"]
    best = study["best_params"] or {}
    return properties(
        f"Study {study['study_id']}",
        [
            ("Name", study["name"]),
            ("Status", study["status"]),
            ("Trials", f"{study['completed']} done, {study['in_flight']} running, {study['failed']} failed,"
                       f" of {study['n_trials']}"),
            ("Best value", study["best_value"]),
            ("Best trial", study["best_trial_number"]),
            *((f"  {name}", value) for name, value in best.items()),
            ("Time so far", duration(study["wall_time_sec"])),
            ("One after another", f"about {duration(study['sequential_estimate_sec'])}"),
            ("Speed-up", f"{speedup:.1f}x (estimate)" if speedup else None),
        ],
    )  # fmt: skip


def hpo_list_cmd(args) -> None:
    def render(studies):
        table = make_table("Studies", "Study", "Name", "Status", "Done", "Best value")
        for s in studies:
            done = f"{s['completed']}/{s['n_trials']}"
            table.add_row(s["study_id"], cell(s["name"]), s["status"], done, cell(s["best_value"]))
        return table

    show(args, connect(args).get("/hpo/studies"), render)


def hpo_status_cmd(args) -> None:
    study = connect(args).get(f"/hpo/studies/{args.study_id}")
    show(args, study, render_study)
    if args.json:
        return
    table = make_table("Trials", "#", "Job", "Status", "Laptop", "Work", "Attempts", "Value")
    for t in study["trials"]:
        table.add_row(
            str(t["trial_number"]), t["job_id"], format_status(t["status"]), cell(t["node_id"]),
            duration(t["active_seconds"]), str(t["attempts"]), cell(t["value"]),
        )  # fmt: skip
    console.print(table)


def hpo_best_cmd(args) -> int:
    study = connect(args).get(f"/hpo/studies/{args.study_id}")
    if study["best_value"] is None:
        raise CliError("No trial has finished yet", 2)
    print(json.dumps({"value": study["best_value"], "params": study["best_params"]}, indent=2))
    return 0


def hpo_cancel_cmd(args) -> None:
    show(args, connect(args).post(f"/hpo/studies/{args.study_id}/cancel"), render_study)


# ── Admin ──
def policy_cmd(args) -> None:
    client = connect(args)
    if args.name:
        policy = client.post("/admin/policy", json={"policy": args.name})["policy"]
    else:
        policy = client.get("/admin/config")["scheduler"]["policy"]
    show(args, {"policy": policy}, lambda data: f"Active policy: {data['policy']}")


def runtime_cmd(args) -> None:
    changes = {"migrate_after_sec": args.migrate_after, "resume_after_idle_sec": args.resume_after}
    settings = connect(args).post("/admin/runtime", json=changes)
    show(
        args,
        settings,
        lambda s: (
            f"A paused job moves after {s['migrate_after_sec']:.0f} s,"
            f" and resumes once the owner is away for {s['resume_after_idle_sec']:.0f} s"
        ),
    )


def drain_cmd(args) -> None:
    show(args, [connect(args).post(f"/nodes/{args.node_id}/{args.action}")], render_nodes)


def oracle_reload_cmd(args) -> None:
    show(
        args,
        connect(args).post("/admin/oracle/reload"),
        lambda data: f"Predictor: {data['model_version'] or 'none available'}",
    )


# ── Experiments ──
def render_run(run: dict) -> Table:
    s = run["summary"] or {}
    goodput = s.get("goodput")
    return properties(
        f"Run {run['run_id']}",
        [
            ("Name", run["name"]),
            ("Policy", run["policy"]),
            ("State", "active" if run["is_active"] else "finished"),
            ("Started", clock(run["started_at"])),
            ("Jobs", f"{s.get('jobs_completed', 0)} of {s.get('jobs_total', 0)} completed"),
            ("Makespan", duration(s.get("makespan_sec"))),
            ("Useful work", duration(s.get("useful_compute_sec"))),
            ("Lost work", duration(s.get("wasted_compute_sec"))),
            ("Goodput", f"{100 * goodput:.1f}%" if goodput is not None else None),
            ("Pauses", s.get("preemptions")),
            ("Moves", s.get("migrations")),
            ("Lost laptops", s.get("node_losses")),
        ],
    )


def experiment_start_cmd(args) -> None:
    body = {"name": args.name, "policy": args.policy, "notes": args.notes}
    show(args, connect(args).post("/experiments", json=body), render_run)


def experiment_finish_cmd(args) -> None:
    show(args, connect(args).post(f"/experiments/{args.run_id}/finish"), render_run)


def experiment_summary_cmd(args) -> None:
    show(args, connect(args).get(f"/experiments/{args.run_id}"), render_run)


# ── Local demo ──
def demo_run_cmd(args):
    """Shows pause and resume with a real job on this computer. Needs no coordinator."""
    console.print(
        Panel.fit(
            "[bold cyan]IDLEGRID: PAUSE AND RESUME ON THIS LAPTOP[/]\n"
            "[dim]Runs a real job here, suspends it as if the owner came back, resumes it and collects the result.[/]",
            border_style="cyan",
        )
    )

    script_map = {
        "pi": EXAMPLE_JOBS_DIR / "monte_carlo_pi.py",
        "matrix": EXAMPLE_JOBS_DIR / "matrix_stress.py",
        "ml": EXAMPLE_JOBS_DIR / "tabular_ml_train.py",
    }

    target_script = script_map.get(args.type, script_map["pi"])
    console.print(f"[bold green]1. Packaging target job:[/] [white]{target_script}[/]")

    bundle_bytes = JobPackager.create_bundle(
        entrypoint_file=target_script, job_name=f"demo_{args.type}", estimated_runtime_sec=30
    )
    console.print(f"   ✓ Bundle generated ({len(bundle_bytes) / 1024:.1f} KB)")

    console.print("\n[bold green]2. Starting the job...[/]")
    runner = JobRunner(log_callback=lambda st, text: sys.stdout.write(f"[NODE-OUT] {text}"))

    runner.setup_workspace(bundle_bytes)
    runner.run_async()

    # Wait 2 seconds of execution
    time.sleep(2.0)

    console.print("\n[bold red]⚡ [SIMULATION EVENT] The laptop's owner moved the mouse![/]")
    console.print("[bold yellow]   Suspending the job's processes...[/]")
    runner.pause()
    console.print(f"   ✓ Job paused, the CPU is free again (status: {runner.current_status.value})")

    # Stay paused for 2.5 seconds to demonstrate
    time.sleep(2.5)

    console.print("\n[bold green]⚡ [SIMULATION EVENT] The owner has left again.[/]")
    console.print("[bold cyan]   Resuming the job where it stopped...[/]")
    runner.resume()

    # Wait for the background run to finish. Calling run_sync() here would run the job a second time.
    res = runner.wait()

    console.print("\n[bold green]3. Collecting the result...[/]")
    out_dir = Path(f"./demo_results/{res.job_id}")
    ResultUnpackager.extract_result_bundle(runner.workspace_dir / "result_bundle.zip", out_dir)

    console.print(
        Panel(
            f"[bold green]✓ Demo complete[/]\n\n"
            f"[bold]Job ID:[/] {res.job_id}\n"
            f"[bold]Final Status:[/] {format_status(res.status).markup}\n"
            f"[bold]Total Duration:[/] {res.metrics.duration_seconds:.2f}s\n"
            f"[bold]Preemption Pauses:[/] {res.metrics.pause_count} (Total Paused: {res.metrics.total_pause_duration_sec:.2f}s)\n"
            f"[bold]Peak RAM Sampled:[/] {res.metrics.peak_ram_mb:.1f} MB\n"
            f"[bold]Artifacts Saved to:[/] {out_dir.resolve()}",
            title="🎉 Done",
            border_style="green",
        )
    )


# ── Arguments ──
class Parser(argparse.ArgumentParser):
    """argparse exits with 2 on wrong usage, but here 2 means that the coordinator refused."""

    def error(self, message: str):
        self.print_usage(sys.stderr)
        self.exit(1, f"{self.prog}: {message}\n")


def global_options(default) -> argparse.ArgumentParser:
    options = argparse.ArgumentParser(add_help=False, argument_default=default)
    options.add_argument("--url", help="address of the coordinator")
    options.add_argument("--token", help="your personal token")
    options.add_argument("--json", action="store_true", default=default or False, help="print raw data")
    return options


def add_bundle_options(command: argparse.ArgumentParser) -> None:
    command.add_argument("--name")
    command.add_argument("--data", nargs="+", metavar="FILE", help="more files or folders the script needs")
    command.add_argument("--ram", type=int, default=1024, metavar="MB", help="free memory it needs")


def build_parser() -> argparse.ArgumentParser:
    parser = Parser(
        prog="gridctl",
        description="Run Python jobs on the team's idle laptops.",
        parents=[global_options(None)],
    )
    # The same options are accepted after the command too, without resetting those given before it.
    everywhere = global_options(argparse.SUPPRESS)

    def add(group, name: str, func, help: str, **kwargs) -> argparse.ArgumentParser:
        command = group.add_parser(name, help=help, description=help, parents=[everywhere], **kwargs)
        command.set_defaults(func=func)
        return command

    main = parser.add_subparsers(dest="command", metavar="COMMAND", required=True)
    add(main, "login", login_cmd, "Save the coordinator's address and your token")

    submit = add(main, "submit", submit_cmd, "Submit a Python script")
    submit.add_argument("script")
    add_bundle_options(submit)
    submit.add_argument("--job-args", nargs="+", metavar="ARG", help="arguments for the script")
    submit.add_argument("--requirements", "-r", help="requirements.txt, kept with the job for reference")
    submit.add_argument("--timeout", type=int, default=3600, metavar="SEC", help="limit, not counting pauses")
    submit.add_argument("--estimated-runtime", type=int, default=300, metavar="SEC", help="your best guess")
    submit.add_argument("--follow", "-f", action="store_true", help="show the output as it appears")
    submit.add_argument("--local", action="store_true", help="run on this computer, without the grid")

    jobs = add(main, "jobs", jobs_cmd, "List jobs")
    jobs.add_argument("--status", action="append", type=str.upper, help="can be given more than once")
    jobs.add_argument("--mine", action="store_true")
    jobs.add_argument("--study")
    jobs.add_argument("--limit", type=int, default=20)

    add(main, "status", status_cmd, "Show a job and its attempts").add_argument("job_id")
    logs = add(main, "logs", logs_cmd, "Show a job's output")
    logs.add_argument("job_id")
    logs.add_argument("--follow", "-f", action="store_true")
    download = add(main, "download", download_cmd, "Download a finished job's files")
    download.add_argument("job_id")
    download.add_argument("--output", "-o", metavar="DIR")
    add(main, "cancel", cancel_cmd, "Cancel a job").add_argument("job_id")
    add(main, "nodes", nodes_cmd, "List the laptops", aliases=["cluster"])

    hpo = main.add_parser("hpo", help="Tune parameters over many laptops").add_subparsers(required=True)
    create = add(hpo, "create", hpo_create_cmd, "Start a study")
    create.add_argument("objective", help="a .py file with: def objective(params) -> float")
    create.add_argument("--space", required=True, metavar="JSON", help="file with the search space")
    add_bundle_options(create)
    create.add_argument("--n-trials", type=int, default=20)
    create.add_argument("--parallel", type=int, default=4, help="trials at the same time")
    create.add_argument("--direction", choices=["maximize", "minimize"], default="maximize")
    create.add_argument("--trial-timeout", type=int, default=1800, metavar="SEC")
    create.add_argument("--estimated-trial-runtime", type=int, default=240, metavar="SEC")
    create.add_argument("--seed", type=int, default=42)
    add(hpo, "list", hpo_list_cmd, "List studies")
    for name, func, text in (
        ("status", hpo_status_cmd, "Show a study and its trials"),
        ("best", hpo_best_cmd, "Print the best parameters as JSON"),
        ("cancel", hpo_cancel_cmd, "Stop a study and its jobs"),
    ):
        add(hpo, name, func, text).add_argument("study_id")

    admin = main.add_parser("admin", help="Control the grid (admins)").add_subparsers(required=True)
    add(admin, "policy", policy_cmd, "Show or change the scheduling policy").add_argument("name", nargs="?")
    runtime = add(admin, "runtime", runtime_cmd, "Change waiting times, e.g. shorter ones for a demo")
    runtime.add_argument("--migrate-after", type=float, metavar="SEC", help="paused this long: move the job")
    runtime.add_argument("--resume-after", type=float, metavar="SEC", help="owner away this long: resume")
    for action, text in (("drain", "Give a laptop no new jobs"), ("undrain", "Give it jobs again")):
        command = add(admin, action, drain_cmd, text)
        command.add_argument("node_id")
        command.set_defaults(action=action)
    add(admin, "oracle-reload", oracle_reload_cmd, "Load the newest idle-time model")

    experiment = main.add_parser("experiment", help="Measure a policy").add_subparsers(required=True)
    start = add(
        experiment, "start", experiment_start_cmd, "Start a run; jobs submitted from now on belong to it"
    )
    start.add_argument("name")
    start.add_argument("--policy", required=True)
    start.add_argument("--notes", default="")
    add(experiment, "finish", experiment_finish_cmd, "End a run and store its totals").add_argument("run_id")
    add(experiment, "summary", experiment_summary_cmd, "Show a run's totals").add_argument("run_id")

    demo = add(main, "demo-run", demo_run_cmd, "Show pause and resume on this computer, without the grid")
    demo.add_argument("--type", choices=["pi", "matrix", "ml"], default="pi")
    return parser


def cli_main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args) or 0
    except CliError as e:
        console.print(f"[bold red]Error:[/] {escape(str(e))}")
        return e.exit_code
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(cli_main())
