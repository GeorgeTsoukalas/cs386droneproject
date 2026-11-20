#!/bin/bash
set -euo pipefail
if ! command -v xdpyinfo >/dev/null 2>&1; then
    echo 'Missing xdpyinfo (x11-utils). Rebuild with: docker compose up -d --build' >&2
    exit 1
fi
children=()
printf '%s\n' starting > /tmp/simulator-status
cleanup() {
    for child in "${children[@]}"; do kill "$child" 2>/dev/null || true; done
}
trap cleanup EXIT
trap 'exit 0' INT TERM
if ! xdpyinfo -display :99 >/dev/null 2>&1; then
    # A stopped container can retain Xvfb's lock and socket after SIGKILL.
    # This display belongs to this dedicated simulator container.
    rm -f /tmp/.X99-lock /tmp/.X11-unix/X99
    Xvfb :99 -screen 0 1280x800x24 -ac -nolisten tcp &
    children+=("$!")
fi
for attempt in {1..30}; do
    if xdpyinfo -display :99 >/dev/null 2>&1; then break; fi
    sleep 1
done
if ! xdpyinfo -display :99 >/dev/null 2>&1; then
    echo 'Virtual display :99 did not become ready within 30 seconds.' >&2
    exit 1
fi
fluxbox >/tmp/fluxbox.log 2>&1 &
children+=("$!")
x11vnc -display :99 -forever -shared -nopw -localhost -rfbport 5900 >/tmp/x11vnc.log 2>&1 &
children+=("$!")
websockify --web=/usr/share/novnc/ 6080 localhost:5900 &
children+=("$!")
cd /root/CrazySim/crazyflie-firmware
launch_dir=tools/crazyflie-simulation/simulator_files/mujoco/launch
case "${SIMULATOR_DRONES:-1}" in
    1) launcher="$launch_dir/sitl_singleagent.sh"; args=(-x 0 -y 0) ;;
    4) launcher="$launch_dir/sitl_multiagent_square.sh"; args=(-n 4) ;;
    *) echo 'SIMULATOR_DRONES must be 1 or 4' >&2; exit 2 ;;
esac
if [ "${SIMULATOR_DRONES:-1}" = 4 ] && [ "${SIMULATOR_HEADLESS:-0}" != 1 ]; then
    export CRAZYSIM_DETACHED_VIEWER=1
    nice -n 10 python3 /usr/local/bin/swarm_viewer.py &
    children+=("$!")
fi
if [ "${SIMULATOR_HEADLESS:-0}" = 1 ] || [ "${CRAZYSIM_DETACHED_VIEWER:-0}" = 1 ]; then
    echo 'Running physics independently of the display.'
    # Keep the generated launcher in the same directory: upstream resolves
    # firmware and model paths relative to its own location.
    headless_launcher="${launcher%.sh}.headless.sh"
    sed '/^[[:space:]]*--vis[[:space:]]*\\$/d' "$launcher" > "$headless_launcher"
    launcher="$headless_launcher"
fi
# A firmware process can stall during sensor calibration under CPU contention.
# Retry the whole simulated world only during boot, before exposing readiness.
firmware_ready() {
    local i log
    for ((i=0; i<${SIMULATOR_DRONES:-1}; i++)); do
        log=sitl_make/build/$i/out.log
        [[ "$log" -nt /tmp/simulator-boot ]] && grep -q 'Starting stabilizer loop' "$log" || return 1
    done
}

for boot in 1 2 3; do
    touch /tmp/simulator-boot
    setsid bash "$launcher" -m cf2x_L250 "${args[@]}" &
    world=$!
    for second in {1..25}; do
        if firmware_ready; then break; fi
        kill -0 "$world" 2>/dev/null || break
        sleep 1
    done
    if firmware_ready; then
        children+=("$world")
        printf '%s\n' ready > /tmp/simulator-status
        break
    fi
    echo "Firmware calibration failed on boot $boot; stopping this simulated world." >&2
    kill -TERM -- "-$world" 2>/dev/null || true
    sleep 1
    kill -KILL -- "-$world" 2>/dev/null || true
    wait "$world" 2>/dev/null || true
    if [[ $boot = 3 ]]; then exit 1; fi
done
set +e
wait -n
status=$?
echo "A simulator or desktop process exited (status $status); stopping container." >&2
exit 1
