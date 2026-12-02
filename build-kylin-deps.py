#!/usr/bin/env python3
"""Build an offline Observer installer for a stock x86_64 Kylin desktop."""

import argparse
import gzip
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile


BASE = "https://archive.kylinos.cn/kylin/KYLIN-ALL/"
INDEX = "main/binary-amd64/Packages.gz"
BINDINGS = (
    "python3-gi", "python3-gi-cairo", "python3-cairo", "libgirepository-1.0-1",
    "gir1.2-atk-1.0", "gir1.2-freedesktop", "gir1.2-gdkpixbuf-2.0",
    "gir1.2-glib-2.0", "gir1.2-gtk-3.0", "gir1.2-pango-1.0", "libpangoxft-1.0-0",
)
INSTALL = r'''#!/bin/sh
set -eu
export LC_ALL=C.UTF-8
release=@@RELEASE@@
if [ "$(dpkg --print-architecture)" != amd64 ]; then
    printf '%s\n' '请使用 x86_64 版本的银河麒麟桌面系统。' >&2
    exit 1
fi
if [ "$(id -u)" != 0 ]; then
    printf '%s\n' '请在该目录打开终端，运行 sudo sh install.sh。' >&2
    exit 1
fi

cd -- "$(dirname -- "$0")"
sha256sum -c SHA256SUMS

work=$(mktemp -d /tmp/observer-install.XXXXXX)
trap 'rm -rf -- "$work"' EXIT
chmod 755 "$work"
mkdir -p "$work/packages" "$work/lists/partial" "$work/cache/partial"
cp packages/*.deb packages/Packages.gz "$work/packages/"
printf 'deb [trusted=yes] file:%s/packages ./\n' "$work" >"$work/sources.list"

local_apt() {
    LC_ALL=C apt-get -o Dir::Etc::sourcelist="$work/sources.list" \
        -o Dir::Etc::sourceparts=- -o Dir::State::lists="$work/lists" \
        -o Dir::Cache::archives="$work/cache" -o Dir::Cache::pkgcache= \
        -o Dir::Cache::srcpkgcache= "$@"
}

local_apt update
if ! local_apt -s --no-install-recommends --no-remove install observer-native >"$work/plan" 2>&1; then
    cat "$work/plan"
    printf '请核对麒麟桌面版本是否为 %s，并通过同版软件源补齐提示的系统依赖。\n' "$release" >&2
    exit 1
fi
local_apt --no-install-recommends --no-remove --yes install observer-native
/usr/bin/observer-native --verify
printf '%s\n' '安装完成。在应用菜单打开「龙源 Observer 原生版」。'
'''
GUIDE = """# 龙源 Observer 离线安装

适用于银河麒麟桌面 V{release} x86_64，请按版本选包。

1. 解压整个 ZIP。
2. 在解压后的目录打开终端，运行 `sudo sh install.sh`。
3. 在应用菜单打开 **龙源 Observer 原生版**。

此包提供 Observer 和官方 Python/GTK 接口组件，使用桌面系统自带的 Python 3、GTK 3 及其系统库。若提示当前系统缺少依赖或版本不匹配，请使用同一麒麟版本和更新级别的软件源补齐。
"""


def download(url):
    with urllib.request.urlopen(url, timeout=30) as response:
        return response.read()


def checked_download(url, expected):
    data = download(url)
    if expected != hashlib.sha256(data).hexdigest():
        raise ValueError("SHA-256 check failed for " + url)
    return data


def package_index(release):
    prefix = "{}dists/{}/".format(BASE, release)
    metadata = download(prefix + "InRelease").decode("utf-8")
    hashes = metadata.partition("\nSHA256:\n")[2].splitlines()
    for line in hashes:
        if not line.startswith(" "):
            break
        digest, _, pathname = line.split()
        if pathname == INDEX:
            return gzip.decompress(checked_download(prefix + INDEX, digest)).decode("utf-8")
    raise ValueError("Official index SHA-256 is missing for " + INDEX)


def binding_packages(index):
    packages = {}
    for paragraph in index.split("\n\n"):
        fields = {}
        for line in paragraph.splitlines():
            if line and not line[0].isspace():
                field, _, value = line.partition(": ")
                fields[field] = value
        package = fields.get("Package")
        if package in BINDINGS:
            packages[package] = fields
    missing = set(BINDINGS) - set(packages)
    if missing:
        raise ValueError("Missing official packages: " + ", ".join(sorted(missing)))
    return packages


def build(release, observer_package, destination):
    index = binding_packages(package_index(release))
    with tempfile.TemporaryDirectory() as directory:
        stage = Path(directory)
        debs = stage / "packages"
        debs.mkdir()
        shutil.copyfile(str(observer_package), str(debs / observer_package.name))
        for name, fields in sorted(index.items()):
            relative_path = fields["Filename"]
            data = checked_download(BASE + relative_path, fields["SHA256"])
            (debs / Path(relative_path).name).write_bytes(data)
            print("{} {}".format(name, fields["Version"]))
        packages = subprocess.check_output(["dpkg-scanpackages", ".", "/dev/null"], cwd=str(debs))
        (debs / "Packages.gz").write_bytes(gzip.compress(packages))
        (stage / "install.sh").write_text(INSTALL.replace("@@RELEASE@@", release), encoding="utf-8")
        (stage / "README.md").write_text(GUIDE.format(release=release), encoding="utf-8")
        files = sorted(path for path in stage.rglob("*") if path.is_file())
        checksums = stage / "SHA256SUMS"
        checksums.write_text("".join("{}  {}\n".format(hashlib.sha256(path.read_bytes()).hexdigest(),
                                                     path.relative_to(stage).as_posix()) for path in files),
                             encoding="ascii")
        destination.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(str(destination), "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in files + [checksums]:
                archive.write(str(path), path.relative_to(stage).as_posix())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release", choices=("10.0", "10.1"))
    parser.add_argument("observer_deb", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    build(args.release, args.observer_deb, args.destination)


if __name__ == "__main__":
    main()
