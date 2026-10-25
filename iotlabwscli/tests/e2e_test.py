# -*- coding:utf-8 -*-
"""End-to-end tests: the clients against the iot-lab-websocket service.

The service runs in the test event loop, with the local API of its tests,
an SSH server for the shell and a TCP server for the sniffer of the node.
Skipped without iotlabwebsocket: tox -e e2e installs it.
"""

# This file is a part of IoT-LAB ws-cli-tools
# Copyright (C) 2015 INRIA (Contact: admin@iot-lab.info)
# Contributor(s) : see AUTHORS file
#
# This software is governed by the CeCILL license under French law
# and abiding by the rules of distribution of free software.  You can  use,
# modify and/ or redistribute the software under the terms of the CeCILL
# license as circulated by CEA, CNRS and INRIA at the following URL
# http://www.cecill.info.
#
# As a counterpart to the access to the source code and  rights to copy,
# modify and redistribute granted by the license, users are provided only
# with a limited warranty  and the software's author,  the holder of the
# economic rights,  and the successive licensors  have only  limited
# liability.
#
# The fact that you are presently reading this means that you have had
# knowledge of the CeCILL license and that you accept its terms.

import asyncio
import json
import os
import struct
import tempfile
import unittest
from unittest.mock import patch

import pytest

from iotlabwscli.pcap import NTP_JAN_1970, ZEP_PORT, PcapWriter
from iotlabwscli.shell import ShellClient
from iotlabwscli.sniffer import SnifferClient
from iotlabwscli.websocket import Connection, Session

asyncssh = pytest.importorskip("asyncssh")
web_application = pytest.importorskip("iotlabwebsocket.web_application")
# Installed in the e2e environment only
# pylint: disable=wrong-import-position,wrong-import-order,import-error
from iotlabwebsocket.api import ApiClient  # noqa: E402
from iotlabwebsocket.clients.ssh_client import ShellConfig  # noqa: E402
from tornado.tcpserver import TCPServer  # noqa: E402
from tornado.testing import bind_unused_port  # noqa: E402

TOKEN = "token"
SESSION = Session("localhost", 123, "user", TOKEN)


def zep_packet(index: int) -> bytes:
    """ZEP v2 packet of an 802.15.4 data frame, with its NTP time."""
    frame = b"\x41\x88" + bytes([index]) + b"\xcd\xab\xff\xff\x01\x00hello"
    return (
        b"EX\x02\x01\x0b\x00\x01\x00\xff"
        + struct.pack("!LL", NTP_JAN_1970 + 1700000000 + index, 0)
        + bytes(14)
        + bytes([len(frame)])
        + frame
    )


async def node_shell(process) -> None:
    """Shell of the node: echoes the input, exits on Ctrl-D with 7."""
    cols, rows, _, _ = process.get_terminal_size()
    process.stdout.write(f"term {cols}x{rows}\r\n".encode())
    while True:
        try:
            data = await process.stdin.read(1024)
        except asyncssh.TerminalSizeChanged as exc:
            process.stdout.write(f"size {exc.width}x{exc.height}\r\n".encode())
            continue
        process.stdout.write(b"got:" + data.replace(b"\x04", b""))
        if not data or b"\x04" in data:
            process.exit(7)
            return


class NodeSniffer(TCPServer):  # pylint: disable=too-few-public-methods
    """Sniffer server of the node: packets cut by TCP, with garbage."""

    async def handle_stream(self, stream, address):  # pylint: disable=unused-argument
        """Send 5 packets to the service, then close."""
        for index in range(5):
            packet = zep_packet(index)
            await stream.write(b"junk" + packet[:10])
            await asyncio.sleep(0.01)
            await stream.write(packet[10:])
        await asyncio.sleep(0.1)
        stream.close()


class TestEndToEnd(unittest.IsolatedAsyncioTestCase):
    """iotlab-ws-shell and iotlab-ws-sniffer through the service."""

    async def asyncSetUp(self):
        """Start the SSH server, the sniffer and the service."""
        self.tmpdir = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.addCleanup(self.tmpdir.cleanup)
        tmp = self.tmpdir.name
        host_key = asyncssh.generate_private_key("ssh-ed25519")
        service_key = asyncssh.generate_private_key("ssh-ed25519")
        service_key.write_private_key(f"{tmp}/id_ed25519")
        ssh = await asyncssh.create_server(
            asyncssh.SSHServer,
            "127.0.0.1",
            0,
            server_host_keys=[host_key],
            authorized_client_keys=asyncssh.import_authorized_keys(
                service_key.export_public_key().decode()
            ),
            process_factory=node_shell,
            encoding=None,
            line_editor=False,
        )
        self.addCleanup(ssh.close)
        ssh_port = ssh.sockets[0].getsockname()[1]
        with open(f"{tmp}/known_hosts", "w", encoding="utf-8") as known:
            known.write(
                f"[localhost]:{ssh_port} "
                f"{host_key.export_public_key().decode()}"
            )

        sock, sniffer_port = bind_unused_port()
        sniffer = NodeSniffer()
        sniffer.add_socket(sock)
        self.addCleanup(sniffer.stop)

        for patcher in (
            patch.object(web_application, "NODE_SNIFFER_PORT", sniffer_port),
            patch(
                "iotlabwebsocket.handlers.http_handler._nodes",
                return_value=json.dumps(
                    {"nodes": ["localhost.local", "m3-1.local"]}
                ),
            ),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

        sock, port = bind_unused_port()
        api = ApiClient("http")
        app = web_application.WebApplication(
            api,
            use_local_api=True,
            token=TOKEN,
            shell_config=ShellConfig(
                f"{tmp}/id_ed25519",
                f"{tmp}/known_hosts",
                port=ssh_port,
            ),
        )
        api.port = str(port)
        server = app.listen(0)
        server.stop()
        server.add_socket(sock)
        self.addCleanup(server.stop)
        self.url = f"ws://127.0.0.1:{port}/ws/local/123"

    async def test_shell(self):
        """Keys reach the shell of the node, its exit status is returned."""
        stdin_r, stdin_w = os.pipe()
        stdout_r, stdout_w = os.pipe()
        try:
            os.write(stdin_w, b"uname -a\n")
            os.close(stdin_w)
            client = ShellClient(
                Connection(SESSION, "local", "localhost"),
                url=f"{self.url}/localhost/shell",
                stdin_fd=stdin_r,
                stdout_fd=stdout_w,
            )
            size = os.terminal_size((100, 30))
            with patch("os.get_terminal_size", return_value=size):
                status = await asyncio.wait_for(client.run(), 10)
            os.close(stdout_w)
            output = os.read(stdout_r, 65536)
        finally:
            for fd in (stdin_r, stdout_r):
                os.close(fd)
        assert status == 7
        # The size of the local terminal, sent before the shell opens or
        # after
        assert (
            output.startswith(b"term 100x30\r\n") or b"size 100x30" in output
        )
        assert b"got:uname -a\n" in output

    async def test_shell_wrong_token(self):
        """The service refuses a shell with a wrong token."""
        client = ShellClient(
            Connection(
                Session("localhost", 123, "user", "wrong"), "local", "a8-1"
            ),
            url=f"{self.url}/a8-1/shell",
        )
        with patch("sys.stderr"):
            assert await asyncio.wait_for(client.run(), 10) == 1

    async def test_shell_no_open_linux(self):
        """A node of the experiment without open Linux has no shell."""
        client = ShellClient(
            Connection(SESSION, "local", "m3-1"), url=f"{self.url}/m3-1/shell"
        )
        with patch("sys.stderr"):
            assert await asyncio.wait_for(client.run(), 10) == 1

    async def test_sniffer(self):
        """The packets of the node are written whole, as ZEP over UDP."""
        with tempfile.TemporaryFile() as out:
            client = SnifferClient(
                Connection(SESSION, "local", "localhost"),
                PcapWriter(out),
                url=f"{self.url}/localhost/sniffer",
            )
            with patch("sys.stderr"):
                await asyncio.wait_for(client.run(), 10)
            out.seek(0)
            data = out.read()
        assert client.packets == 5
        offset = 24
        for index in range(5):
            t_s, _, caplen, _ = struct.unpack_from("=LLLL", data, offset)
            offset += 16
            frame = data[offset : offset + caplen]
            offset += caplen
            assert t_s == 1700000000 + index
            assert struct.unpack_from("!H", frame, 36)[0] == ZEP_PORT
            assert frame[42:] == zep_packet(index)
        assert offset == len(data)
