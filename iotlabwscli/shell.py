# -*- coding:utf-8 -*-
"""iotlabwscli shell on the open Linux of a node."""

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
import signal
import sys
import termios
import tty
from typing import Any

import websockets.exceptions

from iotlabwscli.websocket import Connection, connect, node_url

# Ctrl-D: end of the input of the shell, sent when stdin is a file or a
# pipe that ends (the terminal of the node is a PTY).
EOT = b"\x04"


class ShellClient:  # pylint:disable=too-few-public-methods
    """Terminal of the local user connected to the shell of a node."""

    def __init__(
        self,
        connection: Connection,
        url: str = "",
        stdin_fd: int = 0,
        stdout_fd: int = 1,
    ) -> None:
        self.connection = connection
        self.url = url or node_url(connection, "shell")
        self.stdin_fd = stdin_fd
        self.stdout_fd = stdout_fd
        self.websocket: Any = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._input: asyncio.Queue[bytes | str] = asyncio.Queue()

    def _resize_message(self) -> str | None:
        try:
            size = os.get_terminal_size(self.stdout_fd)
        except OSError:
            return None
        return json.dumps(
            {"resize": {"cols": size.columns, "rows": size.lines}}
        )

    def _on_resize(self) -> None:
        message = self._resize_message()
        if message is not None:
            self._input.put_nowait(message)

    def _on_stdin(self) -> None:
        data = os.read(self.stdin_fd, 4096)
        if not data:
            assert self._loop is not None
            self._loop.remove_reader(self.stdin_fd)
            data = EOT
        self._input.put_nowait(data)

    async def _send_input(self) -> None:
        while True:
            message = await self._input.get()
            await self.websocket.send(message)

    async def _receive(self) -> int:
        async for message in self.websocket:
            if isinstance(message, bytes):
                os.write(self.stdout_fd, message)
                continue
            control = json.loads(message)
            if "exit" in control:
                return int(control["exit"])
            if "error" in control:
                print(f"\r\nShell error: {control['error']}", file=sys.stderr)
                return 1
        print(
            f"\r\nShell closed: {self.websocket.close_reason}", file=sys.stderr
        )
        return 1

    async def run(self) -> int:
        """Run the shell until it exits, return its exit status."""
        self._loop = asyncio.get_running_loop()
        try:
            async with connect(self.connection, self.url) as self.websocket:
                return await self._session()
        except websockets.exceptions.ConnectionClosed as exc:
            print(f"\r\nShell closed: {exc}", file=sys.stderr)
        except (websockets.exceptions.WebSocketException, OSError) as exc:
            print(f"Connection to the shell failed: {exc}", file=sys.stderr)
        finally:
            self.websocket = None
        return 1

    async def _session(self) -> int:
        assert self._loop is not None
        message = self._resize_message()
        if message is not None:
            await self.websocket.send(message)
        self._loop.add_reader(self.stdin_fd, self._on_stdin)
        self._loop.add_signal_handler(signal.SIGWINCH, self._on_resize)
        sender = asyncio.ensure_future(self._send_input())
        try:
            return await self._receive()
        finally:
            sender.cancel()
            self._loop.remove_reader(self.stdin_fd)
            self._loop.remove_signal_handler(signal.SIGWINCH)


def run_shell(connection: Connection) -> int:
    """Run the shell of a node in the local terminal, in raw mode."""
    stdin_fd = sys.stdin.fileno()
    saved = termios.tcgetattr(stdin_fd) if os.isatty(stdin_fd) else None
    try:
        if saved is not None:
            # Every key, Ctrl-C included, goes to the shell of the node
            tty.setraw(stdin_fd)
        return asyncio.run(ShellClient(connection, stdin_fd=stdin_fd).run())
    finally:
        if saved is not None:
            termios.tcsetattr(stdin_fd, termios.TCSADRAIN, saved)
