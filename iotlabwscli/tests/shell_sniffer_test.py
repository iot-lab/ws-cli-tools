# -*- coding:utf-8 -*-
"""Tests of the shell and sniffer commands, against a websocket server."""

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
import io
import json
import os
import struct
import unittest
from unittest.mock import MagicMock, patch

import websockets
from websockets.asyncio.server import serve

from iotlabwscli.pcap import (
    LINKTYPE_ETHERNET,
    LINKTYPE_IEEE802_15_4,
    NTP_JAN_1970,
    ZEP_PORT,
    PcapWriter,
)
from iotlabwscli.shell import EOT, ShellClient, run_shell
from iotlabwscli.sniffer import SnifferClient, sniff
from iotlabwscli.websocket import Connection, Session

SESSION = Session("localhost", 123, "user", "token")
CONNECTION = Connection(SESSION, "grenoble", "a8-1")

# pylint: disable=protected-access


def zep_packet(frame: bytes, seconds: int = 10) -> bytes:
    """ZEP v2 data packet of an 802.15.4 frame."""
    return (
        b"EX\x02\x01"
        + bytes(5)
        + struct.pack("!LL", NTP_JAN_1970 + seconds, 0)
        + bytes(14)
        + bytes([len(frame)])
        + frame
    )


class ServerTestCase(unittest.IsolatedAsyncioTestCase):
    """Websocket server on localhost running handler for each client."""

    requests: list = []

    async def start_server(self, handler) -> str:
        """Start the server, return its URL."""
        self.requests = []

        async def _handler(websocket):
            self.requests.append(
                (websocket.request.path, websocket.request.headers)
            )
            await handler(websocket)

        server = await serve(_handler, "127.0.0.1", 0, subprotocols=["token"])
        self.addAsyncCleanup(self._stop, server)
        port = server.sockets[0].getsockname()[1]
        return f"ws://127.0.0.1:{port}"

    @staticmethod
    async def _stop(server) -> None:
        server.close()
        await server.wait_closed()


class TestShell(ServerTestCase):
    """iotlab-ws-shell client."""

    async def asyncSetUp(self):
        """Pipes for stdin and stdout."""
        self.stdin_r, self.stdin_w = os.pipe()
        self.stdout_r, self.stdout_w = os.pipe()
        os.set_blocking(self.stdout_r, False)
        self.received = []

    async def asyncTearDown(self):
        """Close the pipes."""
        for fd in (self.stdin_r, self.stdin_w, self.stdout_r, self.stdout_w):
            try:
                os.close(fd)
            except OSError:
                pass

    def client(self, url: str) -> ShellClient:
        """Shell client on the pipes of the test."""
        return ShellClient(
            CONNECTION,
            url=url + "/ws/grenoble/123/a8-1/shell",
            stdin_fd=self.stdin_r,
            stdout_fd=self.stdout_w,
        )

    def stdout(self) -> bytes:
        """What the client wrote to stdout."""
        try:
            return os.read(self.stdout_r, 65536)
        except BlockingIOError:
            return b""

    async def test_shell(self):
        """Keys go to the shell, output to stdout, exit status returned."""

        async def handler(websocket):
            await websocket.send(b"prompt# ")
            async for message in websocket:
                self.received.append(message)
                if message == b"exit\r":
                    await websocket.send(json.dumps({"exit": 3}))
                    return
                if isinstance(message, bytes):
                    await websocket.send(b"echo:" + message)

        url = await self.start_server(handler)
        client = self.client(url)
        task = asyncio.ensure_future(client.run())
        await asyncio.sleep(0.2)
        os.write(self.stdin_w, b"ls\r")
        await asyncio.sleep(0.1)
        client._on_resize()
        await asyncio.sleep(0.1)
        os.write(self.stdin_w, b"exit\r")
        assert await asyncio.wait_for(task, 5) == 3
        assert self.stdout() == b"prompt# echo:ls\r"
        assert b"ls\r" in self.received
        path, headers = self.requests[0]
        assert path == "/ws/grenoble/123/a8-1/shell"
        assert headers["Sec-WebSocket-Protocol"] == "user, token, token"

    async def test_shell_resize(self):
        """The terminal size is sent when the shell opens."""

        async def handler(websocket):
            async for message in websocket:
                self.received.append(message)
                await websocket.send(json.dumps({"exit": 0}))
                return

        url = await self.start_server(handler)
        client = self.client(url)
        size = os.terminal_size((132, 43))
        with patch("os.get_terminal_size", return_value=size):
            assert await asyncio.wait_for(client.run(), 5) == 0
        assert json.loads(self.received[0]) == {
            "resize": {"cols": 132, "rows": 43}
        }

    async def test_shell_end_of_input(self):
        """The end of stdin is sent as Ctrl-D."""

        async def handler(websocket):
            async for message in websocket:
                if message == EOT:
                    await websocket.send(json.dumps({"exit": 0}))
                    return

        url = await self.start_server(handler)
        client = self.client(url)
        os.close(self.stdin_w)
        assert await asyncio.wait_for(client.run(), 5) == 0

    async def test_shell_error(self):
        """An error of the service is printed, status 1."""

        async def handler(websocket):
            await websocket.send(json.dumps({"error": "Idle timeout"}))
            await websocket.close(1000, "Idle timeout")

        url = await self.start_server(handler)
        with patch("sys.stderr", new_callable=io.StringIO) as stderr:
            assert await asyncio.wait_for(self.client(url).run(), 5) == 1
        assert "Idle timeout" in stderr.getvalue()

    async def test_shell_closed(self):
        """A websocket closed without exit status gives its reason."""

        async def handler(websocket):
            await websocket.close(1000, "Cannot open more than 2 shells")

        url = await self.start_server(handler)
        with patch("sys.stderr", new_callable=io.StringIO) as stderr:
            assert await asyncio.wait_for(self.client(url).run(), 5) == 1
        assert "Cannot open more than 2 shells" in stderr.getvalue()

    async def test_shell_connection_lost(self):
        """A lost connection is reported."""

        async def handler(websocket):
            websocket.transport.abort()

        url = await self.start_server(handler)
        with patch("sys.stderr", new_callable=io.StringIO) as stderr:
            assert await asyncio.wait_for(self.client(url).run(), 5) == 1
        assert "Shell closed" in stderr.getvalue()

    async def test_shell_connection_failed(self):
        """A failed connection is reported."""
        with patch("sys.stderr", new_callable=io.StringIO) as stderr:
            client = self.client("ws://127.0.0.1:1")
            assert await client.run() == 1
        assert "Connection to the shell failed" in stderr.getvalue()


class TestPcap(unittest.TestCase):
    """pcap stream of the ZEP packets."""

    def test_zep(self):
        """ZEP packets are written in UDP datagrams."""
        out = io.BytesIO()
        writer = PcapWriter(out)
        packet = zep_packet(b"\x41\x88\x01\x02", seconds=10)
        writer.write(packet)
        writer.write(b"short")
        data = out.getvalue()
        magic, _, _, _, _, _, link = struct.unpack_from("=LHHlLLL", data)
        assert magic == 0xA1B2C3D4
        assert link == LINKTYPE_ETHERNET
        t_s, t_us, caplen, length = struct.unpack_from("=LLLL", data, 24)
        assert (t_s, t_us) == (10, 0)
        assert caplen == length == 14 + 20 + 8 + len(packet)
        frame = data[40:]
        assert len(frame) == caplen
        assert frame[12:14] == b"\x08\x00"
        assert struct.unpack_from("!H", frame, 14 + 20 + 2)[0] == ZEP_PORT
        assert frame.endswith(packet)

    def test_raw(self):
        """Raw mode writes the 802.15.4 frames only."""
        out = io.BytesIO()
        writer = PcapWriter(out, raw=True)
        writer.write(zep_packet(b"\x41\x88\x01\x02"))
        data = out.getvalue()
        assert struct.unpack_from("=L", data, 20)[0] == LINKTYPE_IEEE802_15_4
        assert data[40:] == b"\x41\x88\x01\x02"


class TestSniffer(ServerTestCase):
    """iotlab-ws-sniffer client."""

    async def test_sniffer(self):
        """Binary messages are written as packets, text ignored."""
        packets = [zep_packet(b"\x41\x88" + bytes(i)) for i in range(3)]

        async def handler(websocket):
            await websocket.send("ignored text")
            for packet in packets:
                await websocket.send(packet)
            await websocket.close(1000, "Connection to m3-1 is closed")

        url = await self.start_server(handler)
        out = io.BytesIO()
        client = SnifferClient(
            CONNECTION, PcapWriter(out, raw=True), url=url + "/sniffer"
        )
        with patch("sys.stderr", new_callable=io.StringIO) as stderr:
            await asyncio.wait_for(client.run(), 5)
        assert client.packets == 3
        assert "Sniffing a8-1.grenoble" in stderr.getvalue()
        assert out.getvalue()[24:].count(b"\x41\x88") == 3

    async def test_sniffer_failed(self):
        """A failed connection is reported on stderr."""
        client = SnifferClient(
            CONNECTION, MagicMock(), url="ws://127.0.0.1:1/sniffer"
        )
        with patch("sys.stderr", new_callable=io.StringIO) as stderr:
            await client.run()
        assert "failed" in stderr.getvalue()

    async def test_sniffer_lost(self):
        """A lost connection is reported on stderr."""

        async def handler(websocket):
            websocket.transport.abort()

        url = await self.start_server(handler)
        client = SnifferClient(CONNECTION, MagicMock(), url=url + "/sniffer")
        with patch("sys.stderr", new_callable=io.StringIO) as stderr:
            await client.run()
        assert "Disconnected from a8-1.grenoble" in stderr.getvalue()

    async def test_sniff(self):
        """One pcap header for all the nodes."""
        out = io.BytesIO()
        with patch.object(SnifferClient, "run", autospec=True) as run:
            run.return_value = None
            assert await sniff([CONNECTION, CONNECTION], out, False) == 0
        assert run.call_count == 2
        assert len(out.getvalue()) == 24


def test_websockets_version():
    """websockets.asyncio is used by the tests: websockets 13 or later"""
    assert int(websockets.__version__.split(".")[0]) >= 13


@patch("iotlabwscli.shell.asyncio.run", return_value=5)
@patch("iotlabwscli.shell.termios")
@patch("iotlabwscli.shell.tty")
class TestRunShell(unittest.TestCase):
    """Terminal mode of iotlab-ws-shell."""

    def test_terminal(self, tty, termios, run):
        """The terminal is in raw mode during the shell, restored after."""
        with (
            patch("os.isatty", return_value=True),
            patch("sys.stdin") as stdin,
        ):
            stdin.fileno.return_value = 0
            assert run_shell(CONNECTION) == 5
            run.call_args[0][0].close()
        tty.setraw.assert_called_once_with(0)
        termios.tcsetattr.assert_called_once()

    def test_not_a_terminal(self, tty, termios, run):
        """Without a terminal, stdin is used as is."""
        with (
            patch("os.isatty", return_value=False),
            patch("sys.stdin") as stdin,
        ):
            stdin.fileno.return_value = 0
            assert run_shell(CONNECTION) == 5
            run.call_args[0][0].close()
        tty.setraw.assert_not_called()
        termios.tcsetattr.assert_not_called()
