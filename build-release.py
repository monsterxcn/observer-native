#!/usr/bin/env python3
"""Package the native program and the Windows capture scripts."""

import ast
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
VERSION = "1.8.8"
# Every top-level module except the build scripts themselves. Listing them by
# hand is how 1.8.0/1.8.1 shipped without observer_scope.py and died at import.
MODULES = sorted(path.name for path in ROOT.glob("*.py")
                 if not path.name.startswith("build-"))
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


def local_modules(path):
    """Names of the program's own modules that a source file imports."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.split(".")[0])
    return {name for name in names if (ROOT / (name + ".py")).is_file()}


def check_package(programs):
    """Refuse to build a package that cannot even be imported.

    1.8.0 and 1.8.1 shipped without observer_scope.py, so the program exited
    immediately with "No module named 'observer_scope'" and no window.
    """
    installed = {path.stem for path in programs.glob("*.py")}
    problems = ["缺少 {}".format(Path(name).stem) for name in MODULES
                if Path(name).stem not in installed]
    for path in list(programs.glob("*.py")) + [programs / "observer-native"]:
        for name in sorted(local_modules(path)):
            if name not in installed:
                problems.append("{} 引用了未打包的 {}".format(path.name, name))
    if problems:
        raise SystemExit("打包检查未通过：\n  " + "\n  ".join(sorted(set(problems))))
    print("package check: {} modules, imports resolved".format(len(installed)))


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
        for name in MODULES:
            install(ROOT / name, programs / name, 0o644)
        install(ROOT / "observer-native", programs / "observer-native", 0o755)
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
            # The SD-card configuration is the fallback the scope and the
            # 详细信息 page use when a gateway does not announce its layout.
            # Leaving it out of the package is why 1.8.6 shipped every model
            # without one and fell back to the 2.0 defaults (start 0x9007).
            for folder in ("SD", "SD卡"):
                root = source / folder
                if not root.is_dir():
                    continue
                for path in sorted(root.rglob("*")):
                    if path.is_file():
                        install(path, target / folder / path.relative_to(root))
            for file in sorted((source / "debug").iterdir()):
                if file.is_file() and file.suffix.lower() in (".dbg", ".jpg", ".jpeg", ".par", ".scp"):
                    install(file, target / "debug" / file.name)
        check_package(programs)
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
