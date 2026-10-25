# -*- coding:utf-8 -*-
"""iotlabwscli radio sniffer of the nodes, as a pcap stream."""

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
import sys
from typing import BinaryIO

import websockets.exceptions

from iotlabwscli.pcap import PcapWriter
from iotlabwscli.websocket import Connection, connect, node_url

# Nodes whose control node runs the radio sniffer
SNIFFER_NODES = ("a8", "frdm-kw41z", "m3", "nrf52840dk", "samr21")


def log(message: str) -> None:
    """Messages go to stderr: stdout is the pcap stream."""
    print(message, file=sys.stderr, flush=True)


class SnifferClient:  # pylint:disable=too-few-public-methods
    """Receive the ZEP packets of a node."""

    def __init__(
        self, connection: Connection, writer: PcapWriter, url: str = ""
    ) -> None:
        self.connection = connection
        self.writer = writer
        self.url = url or node_url(connection, "sniffer")
        self.packets = 0

    async def run(self) -> None:
        """Write the packets of the node until it disconnects."""
        node_site = f"{self.connection.node}.{self.connection.site}"
        try:
            async with connect(self.connection, self.url) as websocket:
                log(f"Sniffing {node_site}")
                async for message in websocket:
                    if isinstance(message, bytes):
                        self.writer.write(message)
                        self.packets += 1
        except websockets.exceptions.ConnectionClosed as exc:
            log(f"Disconnected from {node_site}: {exc}")
        except (websockets.exceptions.WebSocketException, OSError) as exc:
            log(f"Connection to {node_site} failed: {exc}")


async def sniff(
    connections: list[Connection], out: BinaryIO, raw: bool
) -> int:
    """Write the packets of all the nodes in one pcap stream."""
    writer = PcapWriter(out, raw)
    clients = [SnifferClient(connection, writer) for connection in connections]
    await asyncio.gather(*[client.run() for client in clients])
    return sum(client.packets for client in clients)
