#!/bin/bash
# Offline self test used for the 1.5.1 screenshots: a gateway that speaks the
# Observer protocol, a mock FTP card with FLT records, the app under Xvfb.
# Usage: selftest_lab.sh <output-dir>   (expects Xvfb :99 and the obs-gw namespace)
set -u
APP="/mnt/c/Users/Monstx/Documents/SCADA改造/observer-native"
SW="$APP/software"
OUT="${1:-/tmp/shots}"
CARD=/tmp/observer-card
export DISPLAY=:99 GDK_BACKEND=x11 NO_AT_BRIDGE=1

mkdir -p "$OUT"
rm -rf "$CARD"; mkdir -p "$CARD"
python3 "$APP/_devtest/make_records.py" "$CARD" "$SW/Observer15_V2.2/devices/afe_v3.15.dev" afe 6 >/dev/null
python3 "$APP/_devtest/make_records.py" "$CARD" "$SW/Observer15_V2.2/devices/inu_v3.15.dev" inu 6 >/dev/null

sudo pkill -f "mock_ft[p].py" 2>/dev/null
sudo ip netns exec obs-gw python3 "$APP/_devtest/mock_ftp.py" "$CARD" 21 >/tmp/ftp.log 2>&1 &
sleep 1

cd "$APP" || exit 1
timeout 150 python3 observer-native --profiles-root "$SW" --selftest "$OUT" > /tmp/app_selftest.log 2>&1
echo "exit=$?"
tail -3 /tmp/app_selftest.log
ls -1 "$OUT"
