#!/usr/bin/env python3
"""Package the native program and the Windows capture scripts."""

import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

from profiles import PROFILES, profile_dir


ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "software"
if not SOURCE.is_dir():
    SOURCE = ROOT.parent / "龙源变频器Observer"
VERSION = "1.8.1"
CAPTURE_VERSION = "0.1.1"
CONTROL = """Package: observer-native
Version: {version}
Section: utils
Priority: optional
Architecture: all
Maintainer: SCADA Migration <scada@localhost>
Depends: python3 (>= 3.5), python3-gi, python3-gi-cairo, gir1.2-gtk-3.0
Description: Native Longyuan Observer desktop viewer
 GTK port of the Longyuan Observer program: searches the inverters on
 every local IPv4 address, picks the matching .dev definition and debug
 template automatically and reads variables over UDP.
""".format(version=VERSION)


def install(source, destination, mode=0o644):
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(str(source), str(destination))
    destination.chmod(mode)


def build():
    release = ROOT / "release"
    release.mkdir(exist_ok=True)
    package = release / "observer-native_{}_all.deb".format(VERSION)
    capture = release / "observer-windows-capture_{}.zip".format(CAPTURE_VERSION)
    with tempfile.TemporaryDirectory() as work:
        tree = Path(work) / "package"
        (tree / "DEBIAN").mkdir(parents=True)
        (tree / "DEBIAN/control").write_text(CONTROL, encoding="utf-8")
        programs = tree / "usr/share/observer-native"
        for name in ("observer-native", "observer_data.py", "observer_link.py", "observer_ui.py",
                     "observer_wave.py", "observer_ftp.py", "fault_codes.py", "profiles.py"):
            install(ROOT / name, programs / name, 0o755 if name == "observer-native" else 0o644)
        install(ROOT / "data" / "fault_codes.json", programs / "data" / "fault_codes.json")
        assets = ROOT / "assets"
        if assets.is_dir():
            for asset in assets.iterdir():
                if asset.is_file():
                    install(asset, programs / "assets" / asset.name)
        (tree / "usr/bin").mkdir()
        (tree / "usr/bin/observer-native").symlink_to("../share/observer-native/observer-native")
        install(ROOT / "observer-native.desktop", tree / "usr/share/applications/observer-native.desktop")
        install(ROOT / "README.md", tree / "usr/share/doc/observer-native/README.md")
        for profile in PROFILES:
            source = profile_dir(SOURCE, profile)
            target = programs / "profiles" / profile.key
            for side in ("afe", "inu"):
                device = Path("devices") / "{}_v{}.dev".format(side, profile.revision)
                install(source / device, target / device)
            for file in sorted((source / "debug").iterdir()):
                if file.is_file() and file.suffix.lower() in (".dbg", ".jpg", ".jpeg", ".par", ".scp"):
                    install(file, target / "debug" / file.name)
        subprocess.run([str(programs / "observer-native"), "--verify"], check=True)
        subprocess.run(["dpkg-deb", "--root-owner-group", "-Zxz", "--build", str(tree), str(package)], check=True)
    with zipfile.ZipFile(str(capture), "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in ("Capture-Observer.cmd", "Capture-Observer.ps1", "README.md"):
            archive.write(str(ROOT / "capture" / name), name)
    (release / "SHA256SUMS-{}".format(VERSION)).write_text(
        "".join("{}  {}\n".format(hashlib.sha256(path.read_bytes()).hexdigest(), path.name)
                for path in (package, capture)), encoding="ascii")


if __name__ == "__main__":
    build()
