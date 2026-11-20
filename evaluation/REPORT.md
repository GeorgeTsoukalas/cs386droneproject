# Can three surviving drones finish a four-drone inspection?

Six seconds into the recorded four-drone mission, D2 sent its last inspection result to D3 alone and crashed. D3 forwarded it. At tick 64, D1, D3 and D4 all committed that result for station 5. At tick 68 they agreed on a new view and gave D2’s remaining station, station 9, to D1. The survivors completed all 12 inspections by tick 120.

![MuJoCo viewer after D2 went offline, with eight of twelve stations completed](flights/viewer.png)

## Experiment design

Four independent Python processes each hold a membership view, the complete task allocation and their own ordered delivery history. Each starts with three of 12 stations. The station ID specifies a world-frame horizontal location. Each drone uses its own altitude, from 0.45 to 1.20 m, so a replacement can inspect the same horizontal location from its flight lane. A visit requires two successive distinct firmware pose samples within a 15 cm 3D radius. Inspections model coverage of a location. There is no camera classifier.

The test harness supplies a common logical clock, forwards messages over private process pipes, and injects crashes. It also owns a dedicated actuator and telemetry link for each simulated vehicle so it can land a drone immediately after killing its agent process. Each agent selects its own task and decides locally what to commit. The harness compares replicas as an observer. Its decisions about message timing and process termination are experimental inputs. The clock, harness and physics engine are assumed operational throughout a trial.

### Course protocols

1. **Periodic heartbeat broadcast.** Every two ticks each member broadcasts an ALIVE message. Link delays are independently sampled between one tick and the configured maximum Δ. A survivor suspects a peer once the time since its last received heartbeat exceeds 2 + Δ ticks. It proposes removal in the next broadcast slot. The worst-case detection latency is at most 2 + 2Δ + 1 ticks, including a final heartbeat arriving after the crash. The logical clock advances after each process step, so host scheduling stalls do not generate false suspicions.
2. **Synchronous atomic broadcast.** A slot lasts (f + 1)Δ ticks. At the first round each process broadcasts its local proposals. At every later round it forwards the union it has learned for that slot. All deliveries happen at the end of the slot, ordered by slot number, proposal type, proposer and task or member ID. Completion proposals sort first. Sets suppress repeated copies. A process never applies a suspicion directly to its local plan.
3. **Membership and deterministic reconfiguration.** The replicas validate completions against the previous owner, remove the agreed failed members together, and increment the membership epoch once. They reassign each orphaned unfinished task in station order to the survivor with the fewest unfinished tasks, breaking ties by drone ID. Completed inspections retain their historical owner. An agent continues its current valid task across a change of view.

### Why the survivors agree

For a proposal to reach just a subset of the surviving replicas at the final deadline, it would have to remain hidden through every flooding round. In each such round, an informed sender must crash partway through its sends. An informed sender that survives the round forwards to everyone over the reliable bounded-delay links. Hiding a proposal for f + 1 rounds therefore requires more than f crashes. The survivors deliver identical sets, and the common ordering and deterministic update give identical plans by induction from their initial plan.

The default f = 1 case uses two rounds. Experiments with f = 2 and f = 3 use three and four rounds. A failed sender’s proposal may disappear if it reaches no survivor or relay. An unfinished task is then retried. Physical visits can repeat when a drone crashes before its completion gets through. The safety claim is one committed owner per unfinished station and the same ordered log at each correct replica.

This uses the class concepts of bounded delivery time, fault assumptions and common delivery order. Its transport is a complete graph of reliable point-to-point links. Cristian’s redundant-channel protocol makes different assumptions and has different message and timing bounds. Restarts, network partitions, Byzantine behavior and independent clock synchronization are outside this experiment. [Cristian, *Synchronous Atomic Broadcast for Redundant Broadcast Channels*](https://cseweb.ucsd.edu/classes/wi09/cse223a/fcxcast.pdf)

## Measurements

Detection runs from the injected crash to the first suspicion. Reconfiguration runs from that suspicion to the last surviving replica’s commit of the new view. Recovery spans both intervals. Atomic delivery runs from proposal broadcast to delivery. Mission time ends at the last required commit and excludes simulator startup and landing. The observer compares hash chains over every slot, its ordered proposals and the full plan. It also checks for missing deliveries, unfinished tasks assigned to removed members, and committed inspections without an in-range observation.

### Four Crazyflie firmware instances in MuJoCo

Each flight started with a fresh four-vehicle world. The first two ran with the noVNC viewer open in its own rendering process. The third ran headless. The clocks below are measured at harness tick boundaries in wall seconds. These are individual flights; the repeated timing sweep follows below.

| Flight | First suspicion after crash | From suspicion to new view | Completed | Mission time |
| --- | ---: | ---: | ---: | ---: |
| Healthy | — | — | 12/12 | 10.0 s |
| D2 crashed at 6.0 s | 0.4 s | 0.4 s | 12/12 | 12.0 s |
| D1 crashed at 4.5 s, D3 at 4.8 s | 0.6 s for D1, 0.5 s for D3 | 0.9 s for D1, 0.7 s for D3 | 12/12 | 17.4 s |

In the two-crash flight, D2 and D4 committed the same membership at 6.0 s and took over four unfinished stations between them. Across the three flights the survivors agreed on all 25, 30 and 29 respective slot histories. All 36 committed inspections had two distinct in-range telemetry samples. Every vehicle ended with an estimated altitude below 3.1 cm.

The flight records include per-run JSON summaries and gzip-compressed JSONL event traces for a replay or independent check. [Healthy flight](flights/healthy.json) · [D2 crash](flights/d2.json) · [Two crashes](flights/two.json) · [Raw recordings](flights/)

### Accelerated experiments

Each condition used five routing seeds and one-way delay bounds of 1, 2 and 4 ticks. A model tick represents 100 ms. Each trial launches four real replica processes and uses a kinematic position fixture to make the experiment repeatable. The table gives completion counts and the minimum and maximum mission durations across the 15 trials per row.

| Controller and failure | Finished | Model seconds |
| --- | ---: | ---: |
| Distributed, healthy | 15/15 | 4.8–8.0 |
| Distributed, early D2 crash | 15/15 | 8.0–13.6 |
| Distributed, partial D2 broadcast | 15/15 | 9.0–12.0 |
| Distributed, late D2 crash | 15/15 | 6.0–10.4 |
| Distributed, D1 crash | 15/15 | 7.6–12.8 |
| Distributed, two crashes | 15/15 | 11.4–19.2 |
| Distributed, three crashes | 15/15 | 24.0–46.4 |
| Fixed D1 sequencer, healthy | 15/15 | 4.8–8.0 |
| Fixed D1 sequencer, D1 crash | 0/15 | Timed out at 80.0 |

All 105 distributed trials completed with zero conflicting slot histories, missing deliveries or false suspicions. The fixed-sequencer baseline sends proposals to D1 and delivers only a batch sealed by D1. It lost progress in every trial where D1 crashed. The distributed protocol handled that same failure with three surviving replicas.

For the partial D2 crash with Δ = 2, detection took four ticks and reconfiguration took another four in all five seeds. Increasing Δ to four raised total recovery to 20 ticks. The protocol waits for the entire broadcast slot, so a larger delay bound increases recovery time even when a specific packet arrives early.

![Measured detection, recovery and mission completion times](model-results.png)

The left panel shows the median and full range across five seeds. The right panel pools all three delay bounds. [Trial CSV](model-trials.csv)

## Reproduce the experiments

Run the commands in the repository README. The fault argument is `DRONE:TICK:PEERS`. At that tick the injector forwards the sender’s outgoing messages to a seeded subset of up to PEERS other drones, then kills its process. Previously transmitted packets remain in flight. Use `--faults 2` or `--faults 3` before injecting multiple crashes. The fixed-sequencer comparison is `python3 -m swarm.mission --mode central --crash 1:12:0 --limit 800`. Its nonzero exit status records the incomplete mission.

The JSONL trace records poses, in-range inspections, crash and suspicion events, partial sends, ordered commits and final landing samples. In a commit record, the fields are slot, history digest, plan and ordered proposals. The plan contains the epoch, active IDs, owners indexed by station, and completed station/owner pairs. Firmware sample timestamps are local to a drone. Use the harness tick or wall time for cross-agent measurements.

Regenerate the chart with `python evaluation/plot.py trials.csv figure.png` in an environment with Matplotlib. The model, protocol, tests and CSV evaluation use only the Python standard library.
