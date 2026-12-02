#!/bin/bash
# Full offline self test: simulated gateways in a network namespace, a mock FTP
# card with fault records, the ported GTK application under Xvfb, and
# screenshots written to the given directory.
# Usage: full_test.sh <output-dir> [15mw|2mw]
set -u
ROOT="/mnt/e/Monstx/Desktop/工作/SCADA改造"
APP="$ROOT/observer-native"
OBS="$ROOT/龙源变频器Observer"
OUT="${1:-$OBS/_work/shots2}"
MODEL="${2:-15mw}"
CARD=/tmp/observer-card
export DISPLAY=:99 GDK_BACKEND=x11 NO_AT_BRIDGE=1

if [ "$MODEL" = "2mw" ]; then
  DEV1="$OBS/Observer V2.4.1（二期2MW）/devices/afe_v2.0.dev"
  DEV2="$OBS/Observer V2.4.1（二期2MW）/devices/inu_v2.0.dev"
  D1="afe_v2.0:3:16:$DEV1"
  D2="inu_v2.0:2:16:$DEV2"
else
  DEV1="$OBS/Observer15_V2.2（三期1.5MW）/devices/afe_v3.15.dev"
  DEV2="$OBS/Observer15_V2.2（三期1.5MW）/devices/inu_v3.15.dev"
  D1="afe_v3.15:3:32:$DEV1"
  D2="inu_v3.15:2:32:$DEV2"
fi

mkdir -p "$OUT"
rm -rf "$CARD"; mkdir -p "$CARD"
python3 "$APP/_devtest/make_records.py" "$CARD" "$DEV1" afe 6 >/dev/null
python3 "$APP/_devtest/make_records.py" "$CARD" "$DEV2" inu 6 >/dev/null

bash "$APP/_devtest/lab.sh" setup

# simulated gateway inside the namespace
sudo ip netns exec obs-gw python3 "$OBS/_work/tools/gateway_sim.py" 10.9.0.2 \
  --device "$D1" --device "$D2" >/tmp/simns.log 2>&1 &
SIM_PID=$!
# mock FTP card on the same address, port 21
sudo ip netns exec obs-gw python3 "$APP/_devtest/mock_ftp.py" "$CARD" 21 >/tmp/ftp.log 2>&1 &
FTP_PID=$!
sleep 1.5

echo "=== protocol test ==="
timeout 30 python3 "$APP/_devtest/protocol_test.py" 10.9.0.2 --external 2>&1 | tail -6

pkill -x Xvfb 2>/dev/null
pkill -x openbox 2>/dev/null
sleep 1
Xvfb :99 -screen 0 1500x950x24 >/tmp/xvfb.log 2>&1 &
sleep 1
openbox >/tmp/ob.log 2>&1 &
sleep 1

echo "=== application self test ==="
cd "$APP" || exit 1
timeout 100 python3 observer-native --profiles-root "$OBS" --selftest "$OUT" 2>&1 | tee /tmp/app_selftest.log | tail -25

echo "=== files ==="
ls -1 "$OUT"
echo "=== gateway log ==="
tail -3 /tmp/simns.log
echo "=== ftp log ==="
tail -3 /tmp/ftp.log
kill "$SIM_PID" "$FTP_PID" 2>/dev/null
