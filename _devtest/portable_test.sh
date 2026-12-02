#!/bin/bash
# Run the built offline package end to end: simulated gateway and FTP card in a
# network namespace, the bundled runtime under Xvfb, screenshots written out.
# Usage: portable_test.sh <tarball> <output-dir> [15mw|2mw]
set -u
ROOT="/mnt/e/Monstx/Desktop/工作/SCADA改造"
APP="$ROOT/observer-native"
OBS="$ROOT/龙源变频器Observer"
TARBALL="$1"
OUT="$2"
MODEL="${3:-15mw}"
WORK="$(dirname "$APP")/observer-native/_work/portable-x"
CARD=/tmp/observer-card
export DISPLAY=:99 GDK_BACKEND=x11

if [ "$MODEL" = "2mw" ]; then
  PROFILE="Observer V2.4.1（二期2MW）"; AFE=afe_v2.0; INU=inu_v2.0
else
  PROFILE="Observer15_V2.2（三期1.5MW）"; AFE=afe_v3.15; INU=inu_v3.15
fi
DEVDIR="$OBS/$PROFILE/devices"

rm -rf "$OUT" "$WORK"; mkdir -p "$OUT" "$WORK"
tar -xzf "$TARBALL" -C "$WORK"
PACKAGE="$(find "$WORK" -maxdepth 1 -type d -name 'observer-native-offline-*' | head -1)"

rm -rf "$CARD"; mkdir -p "$CARD"
python3 "$APP/_devtest/make_records.py" "$CARD" "$DEVDIR/$AFE.dev" afe 6 >/dev/null
python3 "$APP/_devtest/make_records.py" "$CARD" "$DEVDIR/$INU.dev" inu 6 >/dev/null

bash "$APP/_devtest/lab.sh" setup >/dev/null
sudo ip netns exec obs-gw python3 "$OBS/_work/tools/gateway_sim.py" 10.9.0.2 \
  --device "$AFE:3:32:$DEVDIR/$AFE.dev" --device "$INU:2:32:$DEVDIR/$INU.dev" >/tmp/sim.log 2>&1 &
sudo ip netns exec obs-gw python3 "$APP/_devtest/mock_ftp.py" "$CARD" 21 >/tmp/ftp.log 2>&1 &
sleep 1.5
pkill -x Xvfb 2>/dev/null
pkill -x openbox 2>/dev/null
sleep 1
Xvfb :99 -screen 0 1500x950x24 >/tmp/xvfb.log 2>&1 &
sleep 1
openbox >/tmp/ob.log 2>&1 &
sleep 1

cd "$PACKAGE" || exit 1
timeout 110 sh start-observer.sh --selftest "$OUT" 2>&1 | tee /tmp/portable.log | grep -E "shot|Traceback|Error|失败" || true
echo "=== files ==="
ls -1 "$OUT"
echo "=== warnings ==="
grep -c "Gtk-WARNING\|Gtk-CRITICAL" /tmp/portable.log || true
