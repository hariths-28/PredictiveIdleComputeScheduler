# Still to be checked on real laptops

Everything so far was tested on Linux with **simulated laptops**: the real agent and real jobs, but a pretend keyboard and
mouse, all on one computer. The items below can't be tested that way. Fill in the table once per laptop.

| # | Check | How | Good if | Windows | macOS | Linux |
|---|---|---|---|---|---|---|
| 1 | Installs from the README | Fresh clone | Under 15 minutes | | | |
| 2 | Input is noticed | `idlegrid-agent idle-test`, then use the keyboard, the touchpad and an external mouse | Falls to 0 each time; the method is not "none" | | | |
| 3 | Pause is quick | Run a job, wait until the laptop is idle, touch it; repeat 20 times. Read `~/.idlegrid/metrics/pause_latency.csv` | 19 of 20 within 1.0 s | | | |
| 4 | Paused means stopped | Task Manager, Activity Monitor or `top` while paused | 0% CPU for the job and everything it started | | | |
| 5 | Resumes | Leave the laptop alone for 2 minutes | The output goes on from where it stopped | | | |
| 6 | You don't notice the job starting | Run "Matrix stress test", come back and type | No delay you can feel | | | |
| 7 | Stays awake while working | Set sleep to 1 minute, plug in, run a 5-minute job without touching anything | Job completes; afterwards the laptop sleeps as usual | | | |
| 8 | Survives sleep | Close the lid during a job for 3 minutes, open it | Job was given to another laptop; the old one is told to stop; one result | | | |
| 9 | Battery | Unplug while a job runs | It pauses, and goes on when plugged in | | | |
| 10 | Screen locked | Lock the screen and wait | The laptop becomes idle and takes jobs | | | |
| 11 | Starts at login | Install autostart, restart | The laptop appears on the dashboard by itself | | | |
| 12 | Cancelling leaves nothing behind | Cancel "Train a random forest" | No Python process of the job is left | | | |
| 13 | Network change | Move from Wi-Fi to a phone hotspot during a job | It reconnects; the job completes once | | | |

Once for the whole grid:
- [ ] **Speed reference.** `REFERENCE_RATE` in `idlegrid/agent/perf.py` is a placeholder. Run `idlegrid-agent benchmark` on the
      coordinator while it is idle, and put its rounds per second there, so that the coordinator's speed is 1.0.
- [ ] **Network.** The table in [network.md](network.md), with every laptop on campus Wi-Fi.
- [ ] **Same packages.** All laptops send the same `worker_env_hash`. Then set `expected_worker_env_hash`.
- [ ] **Two weeks of usage data**, for the predictor: `data_quality_report` in `idlegrid/db/analytics.py` shows how complete it is.
- [ ] **Windows:** suspended jobs, the job's process group and hidden windows. The automatic tests on Windows cover only the
      executor and not a complete agent with a real owner.
- [ ] **macOS:** whether the system asks for permission to read input, and whether `taskpolicy` slows jobs down too much.

Known gaps: on Linux, idle time works on GNOME and on X11 with `xprintidle`; KDE on Wayland is not supported. There is no
installer; the autostart scripts expect the repository and its virtual environment on the laptop.
