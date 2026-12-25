# Running the grid

One laptop is the **coordinator**: it runs MySQL and `idlegrid-dispatcher`. All other laptops run `idlegrid-agent`.

## 1. Coordinator, once
1. Install as in the README and create the databases as in [database.md](database.md).
2. Create a user for each person and give them their token privately.
3. Optional: copy `dispatcher.example.toml` to `dispatcher.toml` and change what you need.

## 2. Coordinator, every time
```bash
export IDLEGRID_DB_URL='mysql+pymysql://idlegrid:<password>@127.0.0.1:3306/idlegrid'
idlegrid-dispatcher
```
The dashboard is at `http://<coordinator>:8000`. Which address to use from other networks: [network.md](network.md).
Run only one dispatcher at a time. Stopping it is safe: laptops keep running their jobs and report back when it returns.

## 3. Share a laptop
```bash
idlegrid-agent connect --url http://<coordinator>:8000 --token <your token>    # once
idlegrid-agent idle-test      # the number must fall to 0 when you touch the keyboard
idlegrid-agent run
```
| The owner wants to | Command |
|---|---|
| stop sharing for now (a running job pauses at once) | `idlegrid-agent disable` |
| share again | `idlegrid-agent enable` |
| allow jobs on battery | `idlegrid-agent run --allow-battery` |
| start it at every login | `scripts/install_autostart_unix.sh run`, or on Windows `scripts\install_autostart_windows.bat run` |

Settings are in `~/.idlegrid/agent.toml`. Jobs run as the laptop's own user and can read that user's files, so only
people you trust may have a token.

## 4. What happens to a job
1. It waits until a laptop is idle, then the policy picks one.
2. The owner touches the laptop: the job is suspended there, checked four times a second, without using the network.
3. The owner is away for 2 minutes: it goes on where it stopped.
4. The owner stays for 5 minutes: it moves to another laptop and **starts from the beginning**. The time already spent
   is counted as lost work.
5. The laptop goes silent: after 15 seconds it is shown as offline, and after 60 more its job starts again elsewhere.
   If the laptop comes back later, its old result is refused, so every job has exactly one result.

## 5. Demo in five minutes
Practise it first on one computer with `idlegrid-dispatcher --sim-nodes 4`.
1. Shorter waits, so that nobody has to stand around: `gridctl admin runtime --migrate-after 60 --resume-after 20`
   (or in the dashboard under Settings).
2. Show **Laptops**. Touch one: it turns to "Owner is here".
3. Start "Train a random forest". Touch the laptop that runs it: "Paused for the owner".
4. Leave it for 20 seconds: the job goes on. Or keep using it for a minute: the job moves, and its page shows both attempts.
5. Start a study, and show how its trials spread over the laptops:
   `gridctl hpo create examples/hpo/objective.py --space examples/hpo/space.json --n-trials 20 --parallel 4`

## 6. Measure a policy
```bash
gridctl experiment start reactive-1 --policy reactive_longest_idle
# submit the jobs, and wait until they are done
gridctl experiment finish <run id>
```
The **Experiments** page compares the policies over all finished runs.

## 7. When something is wrong
| What you see | Reason | What to do |
|---|---|---|
| Laptop shows "Can't take jobs" | Its keyboard and mouse can't be read, it is on battery, or its packages differ | `idlegrid-agent idle-test`; plug it in; install `requirements/worker-env.txt` again |
| Job stays "Waiting" | No idle laptop, or none with enough free memory | Dashboard, Laptops; submit with a smaller `--ram` |
| "This laptop is registered to another user" | It first connected with another person's token | Use that token |
| Agent: "Heartbeat failed" | Coordinator off or address wrong | Open `http://<coordinator>:8000/healthz` in a browser there |
| `/healthz` says `"db": "down"` | MySQL stopped | Start MySQL. The dispatcher recovers by itself |

Logs: `data/logs/dispatcher.log` on the coordinator, and the agent's own window on each laptop.
