#!/bin/bash
# Start Xvfb + openbox + the simulated gateway + the ported Observer.
# Usage: run_ui.sh start|stop|shot <png>|restart
ROOT="/mnt/e/Monstx/Desktop/工作/SCADA改造"
APP="$ROOT/observer-native"
OBS="$ROOT/龙源变频器Observer"
PIDS="$APP/_devtest/pids"
export DISPLAY=:99
mkdir -p "$APP/_devtest"
stop() {
  if [ -f "$PIDS" ]; then
    while read -r pid; do kill "$pid" 2>/dev/null; done < "$PIDS"
    rm -f "$PIDS"
  fi
  pkill -x openbox 2>/dev/null
  pkill -x Xvfb 2>/dev/null
  sleep 1
}
start() {
  Xvfb :99 -screen 0 1400x900x24 >/tmp/xvfb.log 2>&1 &
  echo $! >> "$PIDS"
  sleep 1
  openbox >/tmp/openbox.log 2>&1 &
  echo $! >> "$PIDS"
  sleep 1
  python3 "$OBS/_work/tools/gateway_sim.py" 172.27.219.139 --source 172.27.219.139 >/tmp/sim.log 2>&1 &
  echo $! >> "$PIDS"
  sleep 1
  cd "$APP" || exit 1
  python3 observer-native --profiles-root "$OBS" >/tmp/app.log 2>&1 &
  echo $! >> "$PIDS"
}
case "$1" in
  stop) stop ;;
  start) start ;;
  restart) stop; start ;;
  shot) python3 "$APP/_devtest/shot.py" "$2" ;;
  *) echo "usage: $0 start|stop|restart|shot png" ;;
esac
