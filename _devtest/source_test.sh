#!/bin/bash
# Run the source tree (not the tarball) against the simulated gateway.
set -u
ROOT="/mnt/e/Monstx/Desktop/工作/SCADA改造"
APP="$ROOT/observer-native"
OBS="$ROOT/龙源变频器Observer"
OUT="${1:-/tmp/newsrc}"
MODEL="${2:-15mw}"
export DISPLAY=:99 GDK_BACKEND=x11
if [ "$MODEL" = "2mw" ]; then
  PROFILE="Observer V2.4.1（二期2MW）"; AFE=afe_v2.0; INU=inu_v2.0; FAM=16
else
  PROFILE="Observer15_V2.2（三期1.5MW）"; AFE=afe_v3.15; INU=inu_v3.15; FAM=32
fi
DEVDIR="$OBS/$PROFILE/devices"
rm -rf "$OUT"; mkdir -p "$OUT"
bash "$APP/_devtest/lab.sh" setup >/dev/null
pkill -f gateway_sim.py 2>/dev/null
sudo ip netns exec obs-gw python3 "$OBS/_work/tools/gateway_sim.py" 10.9.0.2 \
  --device "$AFE:3:$FAM:$DEVDIR/$AFE.dev" --device "$INU:2:$FAM:$DEVDIR/$INU.dev" >/tmp/sim.log 2>&1 &
sleep 1.5
cd "$APP" || exit 1
timeout 120 python3 observer-native --profiles-root "$OBS" --selftest "$OUT" 2>&1 | grep -E "shot|Traceback|Error|Exception|失败" | head -40
echo "=== files ==="; ls -1 "$OUT"