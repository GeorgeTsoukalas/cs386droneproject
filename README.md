# CS386 drone project

CrazySim runs Crazyflie firmware in the loop with MuJoCo physics. The Docker setup is based on the course's Apple Silicon example and renders the simulator in a browser through noVNC.

## Four-drone fault-tolerant inspection

Four agent processes inspect 12 predefined locations in one MuJoCo world. Each agent initially owns three locations. If an agent crashes, the survivors detect its missing heartbeats, atomically deliver a membership change, and take over its unfinished work. An inspection requires two distinct pose samples within 15 cm of the station at the drone’s inspection altitude.

### Core concepts

- **Crash-stop failures and synchrony.** A drone's agent can stop permanently, including partway through a broadcast. The protocol assumes a shared logical clock, reliable links with a known delay bound, and a configured maximum number of crashes.
- **Heartbeat failure detection.** Each agent broadcasts periodically. When a heartbeat times out, a survivor suspects the missing agent and proposes its removal.
- **Synchronous atomic broadcast.** Agents relay inspection and membership proposals over a bounded number of rounds. Survivors commit the same batch in the same order, even when a crashing sender reaches only one peer.
- **Replicated mission state and membership.** Each agent keeps a local copy of the membership view, task assignments, and completed inspections. Applying the same ordered updates keeps the surviving copies consistent.
- **Deterministic task reassignment.** Survivors preserve committed inspections and give each unfinished station owned by a failed agent to the survivor with the lightest remaining workload, breaking ties by drone ID.
- **Safety and progress.** The evaluation checks agreement on the commit history and valid task ownership, and measures detection latency, reconfiguration time, and mission completion. A fixed-sequencer baseline illustrates how progress can stop when the coordinator crashes.

[Protocol details and experiment design](evaluation/REPORT.md#experiment-design)

### Video walkthroughs

The following videos pair recorded MuJoCo flights with a replay of the simulator’s seeded message schedule. The mission clock shows when each heartbeat timeout, relay, and commit happens. The final cards report the time when all 12 inspections were committed. The clock continues through landing.

- D2’s last inspection reaches only D3. Watch D3 relay the report and the survivors commit it before reassigning station 9. All inspections were committed at 12.0 s. [Single-crash protocol walkthrough (42 s, MP4)](evaluation/videos/single-crash-protocol.mp4)
- D1 and D3 crash 0.3 seconds apart. Watch their heartbeats stop and the two survivors complete three broadcast rounds before taking over four stations. All inspections were committed at 17.4 s. [Two-crash protocol walkthrough (48 s, MP4)](evaluation/videos/two-crash-protocol.mp4)

From the repository root, start the four-drone world and run the D2 crash scenario. Open the [browser viewer](http://localhost:6080/vnc.html?autoconnect=true&resize=scale) to watch. The mission starts once all four firmware pose streams are available.

```sh
SIMULATOR_DRONES=4 docker compose up -d --build --wait
docker compose exec -T -w /root/my_code simulator python3 -m swarm.mission --backend crazysim --crash 2:60:1 --trace flight.jsonl --summary flight.json
```

D2 crashes at tick 60, about six seconds after mission start. Its last broadcast can reach one peer. The viewer labels each drone and colors each unfinished station by owner. Completed stations turn gray. Watch for the suspects, the committed membership `(1, 3, 4)`, new station owners and 12 completed inspections. The supervisor lands the failed drone using its dedicated flight link. For a fresh trial, run `SIMULATOR_DRONES=4 docker compose up -d --force-recreate --wait`, choose new output filenames, and omit `--crash` for a healthy mission. Stop with `docker compose down`.

The same protocol also runs in accelerated logical time with Python 3.9+ and the standard library. Try one failure, two overlapping failures, or the reproducible experiment matrix.

```sh
python3 -m swarm.mission --crash 2:12:1
python3 -m swarm.mission --faults 2 --crash 2:12:1 --crash 3:14:1
python3 -m unittest discover -s tests -v
python3 -m swarm.evaluate trials.csv
```

[Protocol, assumptions, metrics and measured results](evaluation/REPORT.md) · [Trial data](evaluation/model-trials.csv)

### Optional clock synchronization experiment

The [CS 386C lecture on probabilistic clock synchronization](https://www.cs.utexas.edu/~mok/cs386C/notes/slides/ProbSynchronization.ppt) uses round-trip timestamp exchanges and amortized clock corrections. Enable the clock service with `--clock-sync` on either mission backend.

```sh
python3 -m swarm.mission --clock-sync --trace clocks.jsonl
python3 -m swarm.mission --clock-sync --crash 1:12:0 --trace clocks-master-crash.jsonl
```

D1 is the time reference. D2 through D4 use modeled clocks with different offsets and rates. Each client estimates D1's time from a timestamp and a measured round trip. It retries after a timeout, gives up after three attempts, and probes again later. The first successful reading initializes its logical clock. Later corrections are spread over time so the clock keeps moving forward. The trace records estimates and their uncertainty in model ticks (100 ms per tick), along with failed synchronization cycles.

The clock service is an experiment alongside the mission. Heartbeats and atomic broadcast still use the harness's logical tick, so a failed clock master does not prevent the surviving agents from completing the mission. Clock readings come from the modeled agent clocks.

### Compare membership protocols

The default heartbeat method sends to every peer. The optional successor-check-in method follows Prof. Mok's [Synchronous Group Membership lecture](https://www.cs.utexas.edu/~mok/cs386C/notes/slides/SyncGroupMembership.ppt). Each agent checks in with only its successor in the current view. A missed predecessor check-in triggers an atomically broadcast reform request. In the following slot, current members broadcast join messages. Survivors use the common delivered join set to install the same view and reassign unfinished work. This adaptation starts with a fixed roster, uses the harness clock, and models crash-stop agents. A member that crashes after sending its join may be removed in a later reform.

```sh
python3 -m swarm.mission --membership ring --crash 1:12:0
python3 -m swarm.evaluate heartbeat-trials.csv
python3 -m swarm.evaluate ring-trials.csv --membership ring
```

Each method completed 105 out of 105 distributed model trials without conflicts. For the partial D2 broadcast, median time from crash to committed reassignment was 0.8 model seconds with all-peer heartbeats and 1.2 with ring check-ins. For three crashes, the median of the longest per-crash recovery interval in each trial was 1.8 and 2.8 model seconds, respectively. The ring sends fewer periodic check-in messages but uses an extra join slot to reform the group. For a crash first identified by the missing join, the trace records detection at the reform commit.

## Start the single-drone simulator

Start Docker Desktop. From the repository root, run:

```sh
docker compose up -d --build
docker compose logs -f simulator
```

The first build downloads dependencies and compiles the firmware. Wait for the logs to report that MuJoCo is starting, then open the [simulator viewer](http://localhost:6080/vnc.html?autoconnect=true&resize=scale). Press Ctrl+C in the terminal to stop following the logs and leave the simulator running.

## Check telemetry and run a flight

Run demo 3 to confirm that the Python client can receive pose telemetry. It prints estimated position and yaw for about five seconds.

```sh
docker compose exec -T -w /root/my_code simulator python3 demo.py 3
```

Run demo 7 to command a takeoff to 0.5 m, hover for three seconds, and land.

```sh
docker compose exec -T -w /root/my_code simulator python3 demo.py 7
```

Watch the flight in the viewer. The demo prints the sample count and altitude range, then writes `trajectory.csv` to the repository root. The CSV contains the firmware log timestamp and estimated `x`, `y`, and `z` positions in meters. Check that `z` rises during takeoff and falls during landing. Each successful recording replaces the previous CSV.

## Choose a demo

Replace `7` in the command above with one of these values.

| Argument | Behavior |
| --- | --- |
| `list` | Lists the available demos |
| `1` | Connects and prints firmware, log, and parameter information |
| `2` | Reads firmware parameters and enables the high-level commander |
| `3` | Streams position and yaw with synchronous logging |
| `4` | Streams velocity with callback-based logging |
| `5` | Flies relative moves using `MotionCommander` |
| `6` | Flies absolute waypoints using `PositionHlCommander` |
| `7` | Flies a hover and records the estimated trajectory |

## Run your own Python script

Save your script in the repository root. Compose mounts that directory at `/root/my_code`, so you can edit scripts on the host and run them inside the container.

```sh
docker compose exec -T -w /root/my_code simulator python3 my_script.py
```

Call `cflib.crtp.init_drivers()` before opening a connection. Use `udp://127.0.0.1:19850` as the URI inside the simulator container. Demo 3 in `demo.py` shows how to open the connection and subscribe to telemetry.

## Headless mode and shutdown

For telemetry or flight tests without the MuJoCo viewer, run:

```sh
SIMULATOR_HEADLESS=1 docker compose up -d --build
```

Run `docker compose up -d` to return to viewer mode, or `docker compose down` to stop the simulator.

## Troubleshooting

- If Docker reports a daemon connection error, check that Docker Desktop is running and that your terminal can run `docker info`.
- If the browser or telemetry command cannot connect, check `docker compose ps` and `docker compose logs --tail=100 simulator` for startup errors.
- If port `6080` is already in use, stop the other service or change the published port in `compose.yaml` and use that port in the viewer URL.

[CrazySim source and simulator documentation](https://github.com/gtfactslab/CrazySim)
