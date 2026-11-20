#!/bin/bash
set -euo pipefail
if ! command -v xdpyinfo >/dev/null 2>&1; then
    echo 'Missing xdpyinfo (x11-utils). Rebuild with: docker compose up -d --build' >&2
    exit 1
fi
children=()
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
launcher=tools/crazyflie-simulation/simulator_files/mujoco/launch/sitl_singleagent.sh
if [ "${SIMULATOR_HEADLESS:-0}" = 1 ]; then
    echo 'Running physics without the 3D viewer.'
    # Keep the generated launcher in the same directory: upstream resolves
    # firmware and model paths relative to its own location.
    headless_launcher="${launcher%.sh}.headless.sh"
    sed '/^[[:space:]]*--vis[[:space:]]*\\$/d' "$launcher" > "$headless_launcher"
    launcher="$headless_launcher"
fi
bash "$launcher" -m cf2x_L250 -x 0 -y 0 &
children+=("$!")
set +e
wait -n
status=$?
echo "A simulator or desktop process exited (status $status); stopping container." >&2
exit 1
