#!/bin/sh
set -eu

if [ "$(uname -m)" != x86_64 ]; then
    printf '%s\n' '此离线包适用于海光等 x86_64 电脑。' >&2
    exit 1
fi

observer_root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
observer_runtime=$observer_root/runtime
unset PYTHONPATH PYTHONHOME LD_LIBRARY_PATH LD_PRELOAD GTK_PATH GTK_MODULES GIO_EXTRA_MODULES
export PYTHONHOME="$observer_runtime"
export PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH="$observer_runtime/lib/python3.8/site-packages"
export LOCPATH="$observer_runtime/share/locale" LC_ALL=C.UTF-8
export GI_TYPELIB_PATH="$observer_runtime/lib/typelibs"
export GSETTINGS_SCHEMA_DIR="$observer_runtime/share/schemas"
export GSETTINGS_BACKEND=memory GIO_USE_VFS=local GTK_USE_PORTAL=0 NO_AT_BRIDGE=1
export GIO_MODULE_DIR="$observer_runtime/lib/gio-modules"
export GTK_THEME=Adwaita
export XDG_DATA_DIRS="$observer_runtime/share:${XDG_DATA_DIRS:-/usr/local/share:/usr/share}"
export GDK_PIXBUF_MODULEDIR="$observer_runtime/lib/pixbuf-loaders"

observer_cache=$(mktemp)
trap 'rm -f -- "$observer_cache"' EXIT
"$observer_runtime/lib/ld-linux-x86-64.so.2" --library-path "$observer_runtime/lib" \
    "$observer_runtime/bin/gdk-pixbuf-query-loaders" >"$observer_cache"
export GDK_PIXBUF_MODULE_FILE="$observer_cache"

observer_log=$HOME/.config/observer-native/observer.log
set +e
"$observer_runtime/lib/ld-linux-x86-64.so.2" --library-path "$observer_runtime/lib" \
    "$observer_runtime/bin/python3.8" "$observer_root/app/observer-native" "$@"
observer_status=$?
if [ "$observer_status" -ne 0 ]; then
    printf '\n%s\n' "启动失败。详细记录写在 $observer_log。" >&2
    if command -v zenity >/dev/null 2>&1; then
        zenity --error --title=Observer --no-markup \
            --text="启动失败，详细记录写在 $observer_log。" >/dev/null 2>&1 || true
    fi
fi
exit "$observer_status"
