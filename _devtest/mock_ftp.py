#!/usr/bin/env python3
"""A small read-only FTP server for testing the fault record window.

It serves a directory with the same layout as the converter card
(<root>/afe/fault/*.flt, <root>/inu/fault/*.flt) and implements just the
commands ftplib needs. Standard library only.

    python3 _devtest/mock_ftp.py <root> [port]
"""

import argparse
import os
from pathlib import Path
import socket
import socketserver
import stat
import threading
import time


class Handler(socketserver.StreamRequestHandler):
    passive = None
    cwd = "/"

    def reply(self, text):
        self.wfile.write((text + "\r\n").encode("utf-8", "replace"))

    def resolve(self, path):
        path = path or self.cwd
        if not path.startswith("/"):
            path = self.cwd.rstrip("/") + "/" + path
        parts = []
        for part in path.split("/"):
            if part in ("", "."):
                continue
            if part == "..":
                if parts:
                    parts.pop()
                continue
            parts.append(part)
        target = self.server.root.joinpath(*parts)
        try:
            target.resolve().relative_to(self.server.root.resolve())
        except ValueError:
            return None
        return target

    def listing(self, target):
        lines, names = [], []
        for entry in sorted(target.iterdir()):
            info = entry.stat()
            when = time.strftime("%b %d %H:%M", time.localtime(info.st_mtime))
            kind = "d" if entry.is_dir() else "-"
            lines.append("{}rw-r--r-- 1 ftp ftp {:>10} {} {}".format(kind, info.st_size, when, entry.name))
            names.append(entry.name)
        return lines, names

    def transfer(self, payload):
        self.reply("150 Opening data connection")
        conn, _addr = self.passive.accept()
        try:
            conn.sendall(payload)
        finally:
            conn.close()
            self.passive.close()
            self.passive = None
        self.reply("226 Transfer complete")

    def handle(self):
        self.reply("220 mock fault card ready")
        while True:
            line = self.rfile.readline()
            if not line:
                return
            text = line.decode("utf-8", "replace").strip()
            if not text:
                continue
            command, _, argument = text.partition(" ")
            command = command.upper()
            argument = argument.strip()
            if command == "USER":
                self.reply("331 password required")
            elif command == "PASS":
                self.reply("230 logged in")
            elif command == "SYST":
                self.reply("215 UNIX Type: L8")
            elif command == "FEAT":
                self.reply("211-Features:\r\n SIZE\r\n MDTM\r\n211 End")
            elif command in ("OPTS", "NOOP"):
                self.reply("200 ok")
            elif command == "TYPE":
                self.reply("200 type set")
            elif command == "PWD":
                self.reply('257 "{}"'.format(self.cwd))
            elif command == "CWD":
                # Some cards answer 500/502 here even for a folder that lists
                # perfectly; the client must not treat that as "no folder".
                if not getattr(self.server, "supports_cwd", True):
                    self.reply("500 command not implemented")
                    continue
                target = self.resolve(argument)
                if target is not None and target.is_dir():
                    self.cwd = "/" + str(target.relative_to(self.server.root)).replace(os.sep, "/").strip("/")
                    self.cwd = "/" if self.cwd == "/" else self.cwd
                    self.reply("250 changed to {}".format(self.cwd))
                else:
                    self.reply("550 no such directory")
            elif command == "CDUP":
                self.cwd = "/"
                self.reply("250 ok")
            elif command == "PASV":
                if self.passive is not None:
                    self.passive.close()
                self.passive = socket.socket()
                self.passive.bind((self.request.getsockname()[0], 0))
                self.passive.listen(1)
                port = self.passive.getsockname()[1]
                address = self.request.getsockname()[0]
                numbers = address.split(".")
                self.reply("227 Entering Passive Mode ({},{},{},{},{},{}).".format(
                    numbers[0], numbers[1], numbers[2], numbers[3], port >> 8, port & 0xFF))
            elif command in ("LIST", "NLST"):
                target = self.resolve(argument) if argument else self.resolve(self.cwd)
                if target is None or not target.is_dir():
                    self.reply("550 no such directory")
                    continue
                lines, names = self.listing(target)
                payload = "\r\n".join(names if command == "NLST" else lines).encode("utf-8") + b"\r\n"
                self.transfer(payload)
            elif command == "RETR":
                target = self.resolve(argument)
                if target is None or not target.is_file():
                    self.reply("550 no such file")
                    continue
                self.transfer(target.read_bytes())
            elif command == "SIZE":
                target = self.resolve(argument)
                self.reply("213 {}".format(target.stat().st_size) if target and target.is_file() else "550 no file")
            elif command == "MDTM":
                target = self.resolve(argument)
                if target is not None and target.is_file():
                    self.reply("213 " + time.strftime("%Y%m%d%H%M%S", time.gmtime(target.stat().st_mtime)))
                else:
                    self.reply("550 no file")
            elif command == "QUIT":
                self.reply("221 bye")
                return
            else:
                self.reply("500 not implemented")


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, root, port=0, supports_cwd=True):
        self.root = Path(root).resolve()
        self.supports_cwd = supports_cwd
        socketserver.ThreadingTCPServer.__init__(self, ("", port), Handler)
        self.thread = None

    @property
    def port(self):
        return self.server_address[1]

    def start(self):
        self.thread = threading.Thread(target=self.serve_forever, daemon=True)
        self.thread.start()
        return self

    def stop(self):
        self.shutdown()
        self.server_close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    parser.add_argument("port", nargs="?", type=int, default=2121)
    args = parser.parse_args()
    server = Server(args.root, args.port)
    print("serving {} on port {}".format(server.root, server.port), flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
