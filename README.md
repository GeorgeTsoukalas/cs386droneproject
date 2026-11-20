# CS386 drone project

The simulator runs Crazyflie firmware in the loop with CrazySim and MuJoCo. The container uses software rendering and exposes a noVNC viewer on localhost. The Docker setup is based on the course's Crazyflie example for Apple Silicon.

## Start the simulator

With Docker Desktop running, open a terminal in the project checkout and run:

```sh
docker compose up -d --build
docker compose logs -f simulator
```

The first build downloads dependencies and compiles the firmware. When the logs report that MuJoCo is starting, open the [simulator viewer](http://localhost:6080/vnc.html?autoconnect=true&resize=scale). Ctrl+C exits the log stream and leaves the simulator running.

## Verify telemetry and fly

```sh
docker compose exec -T -w /root/my_code simulator python3 demo.py 3
docker compose exec -T -w /root/my_code simulator python3 demo.py 7
```

Demo 3 streams pose telemetry for five seconds. Demo 7 commands a takeoff to 0.5 m, a three-second hover, and a landing. It saves its estimated trajectory in `trajectory.csv` in the project checkout. The demo connects to the simulated firmware over UDP inside the container.

Run `SIMULATOR_HEADLESS=1 docker compose up -d` to run physics without the MuJoCo viewer. Run `docker compose down` to stop the container.

[CrazySim source and simulator documentation](https://github.com/gtfactslab/CrazySim)
