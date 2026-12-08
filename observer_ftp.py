"""Fault records on the converter card, read over FTP.

The original Observer opened the card's FTP share in Explorer; the ported
program lists the same afe/fault and inu/fault folders in its own window.
Only the Python standard library is used (ftplib), so the offline package
needs nothing extra.

Record names look like

    BZ10 3 2026-11-08 14#55#03 0x0006.flt

where the trailing hexadecimal value is the fault code.
"""

from collections import namedtuple
from datetime import datetime
import ftplib
import io
import json
import os
from pathlib import Path
import re
import socket

FaultRecord = namedtuple("FaultRecord", "side name prefix when code path")

_NAME = re.compile(
    r"^(?P<prefix>.*?)\s*(?P<date>\d{4}-\d{2}-\d{2})\s+"
    r"(?P<h>\d{1,2})[#:](?P<m>\d{2})[#:](?P<s>\d{2})\s+"
    r"0[xX](?P<code>[0-9a-fA-F]{1,8})(?P<ext>\.[A-Za-z0-9]+)?$"
)

SIDES = ("afe", "inu")


def _ini_value(text, section, key):
    """First value of ``key`` in ``section`` of an INI text, or None."""
    current = None
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith((";", "#")):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1].strip().lower()
            continue
        if current != section:
            continue
        name, equals, value = line.partition("=")
        if equals and name.strip().lower() == key:
            return value.strip()
    return None


def fault_paths(side, configured=None):
    """Every FTP path that may hold this side's records, most likely first.

    The card dump keeps the gateway's own tree: config/config.ini, afe/fault,
    inu/fault. The gateway files themselves still name the internal mount
    (/disk/<side>/fault via <side>.ini [dir] fault=), so the same path with the
    disk level dropped is what the FTP share actually serves. A 550 cannot tell
    "no such folder" from "no records", so every form is offered.
    """
    paths = []

    def add(path):
        path = (path or "").strip().lstrip("/")
        if not path:
            return
        for candidate in (path, "/" + path):
            if candidate not in paths:
                paths.append(candidate)

    if configured:
        add(configured)
        stripped = configured.strip().lstrip("/")
        if stripped.startswith("disk/"):
            add(stripped[len("disk/"):])
    add("{side}/fault".format(side=side))
    add("disk/{side}/fault".format(side=side))
    return paths


def parse_record_name(side, name, path=None):
    """Parse 'BZ10 3 2026-11-08 14#55#03 0x0006.flt'; None when it is not one."""
    stem = name.rsplit("/", 1)[-1]
    if not stem.lower().endswith(".flt"):
        return None
    match = _NAME.match(stem.rsplit(".", 1)[0] + (".flt" if stem.lower().endswith(".flt") else ""))
    if not match:
        return None
    try:
        when = datetime(int(match.group("date")[:4]), int(match.group("date")[5:7]),
                        int(match.group("date")[8:10]), int(match.group("h")),
                        int(match.group("m")), int(match.group("s")))
    except ValueError:
        return None
    prefix = match.group("prefix").strip()
    return FaultRecord(side, stem, prefix, when, int(match.group("code"), 16), path or stem)


class FaultError(Exception):
    """A message that can be shown to the operator."""


def _empty_reply(error):
    """A 550 on a listing means the folder has no records, not that it failed.

    The cards answer an empty afe/fault with "550 No files found"; reporting
    that as an error is what made an empty 故障记录 page look broken.
    """
    text = str(error)
    return text.startswith("550") or "No files" in text or "not found" in text.lower()


class FaultClient:
    """Small wrapper around ftplib with passive mode and clear errors."""

    def __init__(self, host, port=21, user="anonymous", password="anonymous@",
                 timeout=8.0, encoding="utf-8"):
        self.host = host
        self.port = int(port or 21)
        self.user = user or "anonymous"
        self.password = password or ""
        self.timeout = timeout
        self.encoding = encoding
        self.ftp = None
        self.last_dir = None

    # -- connection ------------------------------------------------------
    def connect(self):
        if self.ftp is not None:
            return self.ftp
        ftp = ftplib.FTP()
        ftp.encoding = self.encoding
        try:
            ftp.connect(self.host, self.port, timeout=self.timeout)
        except (socket.timeout, OSError) as exc:
            raise FaultError("无法连接 {}:{} · {}".format(self.host, self.port, exc)) from exc
        try:
            ftp.login(self.user, self.password)
        except ftplib.error_perm as exc:
            if self.encoding != "latin-1":
                # some cards answer with GBK text that breaks the UTF-8 decoder
                ftp.encoding = "latin-1"
        try:
            ftp.set_pasv(True)
            ftp.voidcmd("TYPE I")
        except ftplib.all_errors as exc:
            ftp.close()
            raise FaultError("FTP 登录失败 · {}".format(exc)) from exc
        self.ftp = ftp
        return ftp

    def close(self):
        if self.ftp is not None:
            try:
                self.ftp.quit()
            except ftplib.all_errors:
                self.ftp.close()
            self.ftp = None

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, *_exc):
        self.close()

    # -- browsing --------------------------------------------------------
    def _with_encoding(self, action):
        """Run one directory operation, retrying when the card's names are not UTF-8.

        The card's FTP server sends file names as GBK bytes. ftplib decodes
        them with `encoding`, and a UnicodeDecodeError used to escape the
        worker thread — the window stayed "busy" for ever and every later
        refresh did nothing.
        """
        last = None
        for encoding in (self.encoding, "gb18030", "latin-1"):
            try:
                return action(self.connect())
            except UnicodeDecodeError as exc:
                last = exc
                self.close()
                self.encoding = encoding
        raise FaultError("FTP 目录名编码无法识别 · {}".format(last))

    def _listing(self, path):
        def attempt(ftp):
            # List first, never probe with CWD: the cards' small FTP servers
            # answer 500/502 to CWD (or only accept absolute paths), and the
            # 1.8.4 probe turned that into "目录不存在" for a folder that lists
            # perfectly well. A 550 on the listing itself means the folder
            # holds no records, which is the normal state of an empty card.
            try:
                entries = list(ftp.mlsd(path, facts=["type"]))
                return [(name, facts.get("type", "file")) for name, facts in entries]
            except UnicodeDecodeError:
                raise
            except (ftplib.error_perm, ftplib.error_proto, ftplib.error_temp, AttributeError):
                pass
            try:
                names = ftp.nlst(path)
            except UnicodeDecodeError:
                raise
            except ftplib.error_perm as exc:
                if _empty_reply(exc):
                    return []
                raise
            return [(name.rsplit("/", 1)[-1], "file") for name in names]

        try:
            return self._with_encoding(attempt)
        except FaultError:
            raise
        except ftplib.all_errors as exc:
            raise FaultError("读取目录 {} 失败 · {}".format(path, exc)) from exc

    def _fault_dir(self, side):
        """The fault path the gateway itself records, or None.

        Read the card's own files, in the order the gateway writes them:
        <side>.ini ([dir] fault=), then config/config.ini ([<side>_dir]
        fault=), then config.ini. This is the "use the gateway's own file"
        rule: a merged program that only knows one layout gets the other
        generation wrong.
        """
        cached = getattr(self, "_fault_dirs", None)
        if cached is None:
            cached = self._fault_dirs = {}
        if side in cached:
            return cached[side]
        value = None
        for path, section in (("{}.ini".format(side), "dir"),
                              ("config/config.ini", "{}_dir".format(side)),
                              ("config.ini", "{}_dir".format(side))):
            try:
                text = self.read_text(path)
            except FaultError:
                continue
            value = _ini_value(text, section, "fault")
            if value:
                break
        cached[side] = value
        return value

    def list_faults(self, side):
        """Records in the side's fault folder, newest first.

        The share root differs between gateway generations: Observer15/20
        mount the card root (fault=/disk/afe/fault), the older ones expose
        <side>/fault. Both answer 550 for a path they do not have, and also
        for a folder that holds no records, so a 550 cannot decide which one
        is right — every candidate is tried and the first that actually lists
        records is used. Reporting the first 550 as "目录为空" is what made an
        Observer15/20 record list look empty while it sat one level up.
        """
        errors = []
        for path in fault_paths(side, self._fault_dir(side)):
            try:
                entries = self._listing(path)
            except FaultError as exc:
                errors.append(str(exc))
                continue
            records = []
            for name, kind in entries:
                if kind == "dir":
                    continue
                record = parse_record_name(side, name,
                                           "/{}/{}".format(path.strip("/"), name))
                if record is not None:
                    records.append(record)
            if records:
                records.sort(key=lambda item: item.when, reverse=True)
                self.last_dir = path
                return records
        if errors:
            raise FaultError(errors[-1])
        return []

    def read_text(self, path):
        """Read one small text file (config.ini) from the card into memory."""
        def attempt(ftp):
            buffer = io.BytesIO()
            ftp.retrbinary("RETR " + path, buffer.write)
            return buffer.getvalue()
        try:
            raw = self._with_encoding(attempt)
        except FaultError:
            raise
        except ftplib.all_errors as exc:
            raise FaultError("读取 {} 失败 · {}".format(path, exc)) from exc
        for encoding in ("gb18030", "utf-8", "latin-1"):
            try:
                return raw.decode(encoding)
            except UnicodeDecodeError:
                continue
        return raw.decode("latin-1", "replace")

    def download(self, record, folder):
        """Fetch one record into folder (records are a few hundred kB)."""
        ftp = self.connect()
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / record.name
        temporary = target.with_suffix(target.suffix + ".part")
        try:
            with open(temporary, "wb") as handle:
                ftp.retrbinary("RETR " + record.path, handle.write)
        except ftplib.all_errors as exc:
            try:
                temporary.unlink()
            except OSError:
                pass
            raise FaultError("下载 {} 失败 · {}".format(record.name, exc)) from exc
        os.replace(temporary, target)
        return target


# -- settings ------------------------------------------------------------

SETTINGS = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "observer-native" / "settings.json"


def load_settings():
    try:
        return json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_settings(data):
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    temporary = SETTINGS.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.chmod(temporary, 0o600)
    os.replace(temporary, SETTINGS)


def ftp_settings(host):
    """Host specific settings with sane defaults (anonymous read-only card)."""
    entry = dict(load_settings().get("ftp", {}).get(host, {}))
    entry.setdefault("user", "anonymous")
    entry.setdefault("password", "anonymous@")
    entry.setdefault("port", 21)
    return entry


def remember_ftp(host, user, password, port=21):
    data = load_settings()
    data.setdefault("ftp", {})[host] = {"user": user, "password": password, "port": int(port)}
    save_settings(data)


def recording_dir():
    """Where a finished scope capture is written, configurable in 通讯与存储."""
    raw = load_settings().get("save", {}).get("dir")
    return Path(raw).expanduser() if raw else Path.home() / "Observer录波"


def remember_recording_dir(path):
    data = load_settings()
    data.setdefault("save", {})["dir"] = str(path)
    save_settings(data)
