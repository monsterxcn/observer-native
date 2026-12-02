#!/usr/bin/env python3
"""Build the x86_64 portable release from a prepared Ubuntu 20.04 rootfs."""

import argparse
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile


HERE = Path(__file__).resolve().parent
LIB = "/usr/lib/x86_64-linux-gnu"
PYTHON = "/usr/lib/python3.8"
MODULES = "/usr/lib/python3/dist-packages"
PIXBUF = LIB + "/gdk-pixbuf-2.0"


def copy(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def copy_tree(source, destination):
    shutil.copytree(source, destination, ignore=shutil.ignore_patterns(
        "__pycache__", "*.pyc", "test", "tests", "sitecustomize.py"))


def run_in(rootfs, *args):
    return subprocess.check_output(["chroot", str(rootfs), *args], text=True)


def stage_runtime(rootfs, runtime):
    def source(path):
        return rootfs / path.lstrip("/")

    files = {
        "/usr/bin/python3.8": "bin/python3.8",
        PIXBUF + "/gdk-pixbuf-query-loaders": "bin/gdk-pixbuf-query-loaders",
        "/lib/x86_64-linux-gnu/ld-2.31.so": "lib/ld-linux-x86-64.so.2",
    }
    for suffix in ("jpeg", "png", "svg"):
        filename = "libpixbufloader-{}.so".format(suffix)
        files[PIXBUF + "/2.10.0/loaders/" + filename] = "lib/pixbuf-loaders/" + filename
    for path, destination in files.items():
        copy(source(path), runtime / destination)

    copy_tree(source(PYTHON), runtime / "lib/python3.8")
    for package in ("gi", "cairo"):
        copy_tree(source(MODULES + "/" + package), runtime / "lib/python3.8/site-packages" / package)
    copy_tree(source(LIB + "/girepository-1.0"), runtime / "lib/typelibs")
    copy_tree(source("/usr/lib/locale/C.UTF-8"), runtime / "share/locale/C.UTF-8")
    copy(source("/usr/share/glib-2.0/schemas/gschemas.compiled"), runtime / "share/schemas/gschemas.compiled")
    copy_tree(source("/usr/share/mime"), runtime / "share/mime")
    copy_tree(source("/usr/share/icons/Adwaita"), runtime / "share/icons/Adwaita")
    copy(source("/usr/share/icons/hicolor/index.theme"), runtime / "share/icons/hicolor/index.theme")
    (runtime / "lib/gio-modules").mkdir()

    roots = list(files)
    roots.extend("/" + str(path.relative_to(rootfs)) for path in source(PYTHON + "/lib-dynload").glob("*.so"))
    for package in ("gi", "cairo"):
        roots.extend("/" + str(path.relative_to(rootfs)) for path in source(MODULES + "/" + package).glob("*.so"))
    # Gtk is loaded at runtime through its typelib. Include the entry points
    # not necessarily linked by the Python or GTK binaries directly.
    roots.extend(LIB + "/" + name for name in (
        "libgtk-3.so.0", "libgirepository-1.0.so.1", "libpangoxft-1.0.so.0",
        "libpangoft2-1.0.so.0", "libnss_files.so.2", "libnss_dns.so.2",
    ) if source(LIB + "/" + name).exists())
    libraries = {}
    for path in roots:
        if path.endswith("ld-2.31.so"):
            continue
        for line in run_in(rootfs, "/usr/bin/ldd", path).splitlines():
            if "=> not found" in line:
                raise ValueError("{}: {}".format(path, line.strip()))
            match = re.match(r"\s*(\S+) => (/\S+) ", line)
            if match:
                name, file = match.groups()
                libraries[name] = file
    for path in roots:
        if path.startswith(LIB + "/lib"):
            libraries[Path(path).name] = path
    for name, file in libraries.items():
        copy(source(file), runtime / "lib" / name)
    for prefix in ("libnss_files.so.2", "libnss_dns.so.2"):
        copy(source(LIB + "/" + prefix), runtime / "lib" / prefix)

    package_files = {}
    for manifest in source("/var/lib/dpkg/info").glob("*.list"):
        if manifest.stem.endswith(":i386"):
            continue
        for path in manifest.read_text(encoding="utf-8").splitlines():
            package_files[path] = manifest.stem
    packages = set()
    for path in set(files) | set(libraries.values()):
        alternative = "/usr" + path if path.startswith("/lib/") else path.removeprefix("/usr")
        package = package_files.get(path) or package_files.get(alternative)
        if not package:
            raise ValueError("No runtime package owns {}".format(path))
        packages.add(package)
    packages.update(("python3-gi", "python3-gi-cairo", "python3-cairo", "python3.8-minimal",
                     "libpython3.8-stdlib", "gsettings-desktop-schemas", "shared-mime-info",
                     "libc-bin", "adwaita-icon-theme", "hicolor-icon-theme",
                     "gir1.2-gtk-3.0", "gir1.2-atk-1.0", "gir1.2-freedesktop",
                     "gir1.2-gdkpixbuf-2.0", "gir1.2-glib-2.0", "gir1.2-pango-1.0"))
    notices = runtime / "licenses"
    notices.mkdir()
    copy_tree(source("/usr/share/common-licenses"), notices / "common-licenses")
    for package in sorted(packages):
        short_name = package.split(":")[0]
        copyright_file = source("/usr/share/doc/" + short_name + "/copyright")
        if copyright_file.is_file():
            copy(copyright_file, notices / (short_name + ".txt"))
    versions = run_in(rootfs, "/usr/bin/dpkg-query", "-W", "-f=${binary:Package}\t${Version}\t${source:Package}\n", *sorted(packages))
    (notices / "packages.tsv").write_text(versions, encoding="utf-8")
    (notices / "SOURCE.txt").write_text(
        "Ubuntu 20.04 (focal) source packages are available from\n"
        "https://archive.ubuntu.com/ubuntu/pool/ and https://security.ubuntu.com/ubuntu/pool/\n"
        "See packages.tsv for binary versions and source package names.\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rootfs", type=Path, help="Ubuntu 20.04 amd64 root with Python 3.8, Gtk3 and GI Cairo")
    parser.add_argument("deb", type=Path, help="application DEB from build-release.py")
    args = parser.parse_args()
    version = subprocess.check_output(["dpkg-deb", "-f", str(args.deb), "Version"], text=True).strip()
    stem = "observer-native-offline-{}-x86_64".format(version)
    output = args.deb.resolve().parent / (stem + ".tar.gz")
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        exploded = work / "deb"
        stage = work / stem
        subprocess.run(["dpkg-deb", "-x", str(args.deb), str(exploded)], check=True)
        copy_tree(exploded / "usr/share/observer-native", stage / "app")
        stage_runtime(args.rootfs.resolve(), stage / "runtime")
        launcher = stage / "start-observer.sh"
        copy(HERE / "portable/启动Observer.sh", launcher)
        launcher.chmod(0o755)
        copy(HERE / "README.md", stage / "README.md")
        subprocess.run([str(launcher), "--verify"], check=True)
        with tarfile.open(output, "w:gz", compresslevel=6) as archive:
            archive.add(stage, arcname=stem)
    checksum = hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_suffix(output.suffix + ".sha256").write_text("{}  {}\n".format(checksum, output.name), encoding="ascii")
    print(output)


if __name__ == "__main__":
    main()
