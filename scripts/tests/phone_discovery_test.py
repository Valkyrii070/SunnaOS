#!/usr/bin/env python3
"""A phone finds Bifrost over UDP, then connects with KDE Connect's TLS roles."""

import contextlib
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import tempfile
import time

from PySide6.QtCore import QCoreApplication


def until(check, description):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if check():
            return
        time.sleep(0.02)
    raise AssertionError(description)


def discovery(home, occupied=False, family=socket.AF_INET):
    with contextlib.ExitStack() as resources:
        if occupied:
            blocker = resources.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            blocker.bind(("0.0.0.0", ph.UDP_PORT))
        env = dict(os.environ, XDG_CONFIG_HOME=str(home))
        log_path = home.parent / f"{home.name}.log"
        log = resources.enter_context(log_path.open("w"))
        daemon = resources.enter_context(subprocess.Popen(
            [sys.executable, os.environ.get("HUGINN_PHONED_UNDER_TEST", str(root / "apps/huginn_phoned.py")), "--any-caller"],
            env=env, stdout=log, stderr=subprocess.STDOUT))
        resources.callback(daemon.terminate)

        def listening():
            output = log_path.read_text()
            assert daemon.poll() is None, output
            return next((int(line.split()[-1]) for line in output.splitlines() if "listening on" in line), None)

        until(listening, "Bifrost did not open a TCP listener")
        port = listening()

        desktop_cert = home / "huginn/phone/cert.pem"
        desktop_id = ph.common_name(ph.pem_to_der(desktop_cert.read_text()))
        peer = ph.Me(home / "peer", "Discovery test phone", "phone")
        hello = ph.packet("kdeconnect.identity", peer.identity(1764))
        desktop, phone = ("127.0.0.1", "127.0.0.2") if family == socket.AF_INET else ("::1", "::1")
        with socket.socket(family, socket.SOCK_DGRAM) as udp:
            if not occupied:
                udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                udp.settimeout(5)
                if family == socket.AF_INET:
                    udp.bind((phone, ph.UDP_PORT))
            udp.sendto(hello, (desktop, ph.UDP_PORT))
            if not occupied and family == socket.AF_INET:
                advertisement, _ = udp.recvfrom(8192)
                assert json.loads(advertisement)["body"]["tcpPort"] == port
        # Simulate the phone learning the TCP endpoint through mDNS when UDP is unavailable.
        raw = resources.enter_context(socket.create_connection((desktop, port), 5))
        raw.sendall(ph.packet("kdeconnect.identity", peer.identity(target=(desktop_id, "8"))))
        tls_context = peer.server(desktop_cert.read_text())
        tls_context.maximum_version = ssl.TLSVersion.TLSv1_2
        tls = resources.enter_context(tls_context.wrap_socket(raw, server_side=True))
        tls.sendall(ph.packet("kdeconnect.identity", peer.identity()))
        with tls.makefile("rb") as stream:
            assert json.loads(stream.readline())["body"]["deviceId"] == desktop_id

        backend = Phone()
        until(lambda: any(row["id"] == peer.id and row["here"] and not row["paired"] for row in backend.devices),
              "the Phone backend never showed the unpaired phone")
        print(f"ok   Phone shows the TLS peer ({home.name})")


if __name__ == "__main__":
    assert os.geteuid() != 0, "run as a regular user"
    if "--private-bus" not in sys.argv:
        os.execvp("dbus-run-session", ["dbus-run-session", "--", sys.executable, *sys.argv, "--private-bus"])
    root = Path(sys.argv[1]).resolve()
    sys.path.insert(0, str(root / "apps"))
    import huginn_phoned as ph
    from huginn_extra import Phone

    app = QCoreApplication([])
    with tempfile.TemporaryDirectory() as temp:
        discovery(Path(temp) / "ipv4")
        discovery(Path(temp) / "udp-occupied", occupied=True)
        discovery(Path(temp) / "ipv6", family=socket.AF_INET6)
