# -*- coding:utf-8 -*-
"""iotlabwscli pcap output of the ZEP packets of the radio sniffer."""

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

import struct
from typing import BinaryIO

ZEP_PORT = 17754
ZEP_HDR_LEN = 32
ZEP_TIME_IDX = 9
# http://www.tcpdump.org/linktypes.html
LINKTYPE_ETHERNET = 1
LINKTYPE_IEEE802_15_4 = 195  # with FCS
# 1970 - 1900 in seconds
NTP_JAN_1970 = 2208988800
NTP_SECONDS_FRAC = 1 << 32

# Empty MAC addresses, IPv4
ETH_HDR = struct.pack("!6s6sH", bytes(6), bytes(6), 0x0800)
LOCALHOST = 0x7F000001


def ip_checksum(header: bytes) -> int:
    """Checksum of an IPv4 header.

    >>> header = "450000730000400040110000c0a80001c0a800c7"
    >>> hex(ip_checksum(bytes.fromhex(header)))
    '0xb861'
    """
    words = struct.unpack(f"!{len(header) // 2}H", header)
    total = sum(words)
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return total ^ 0xFFFF


def zep_timestamp(packet: bytes) -> tuple[int, int]:
    """Unix time (s, us) of a ZEP packet, from its NTP timestamp.

    >>> zep_timestamp(bytes(9) + struct.pack("!LL", NTP_JAN_1970 + 3, 1 << 31))
    (3, 500000)
    """
    seconds, fraction = struct.unpack_from("!LL", packet, ZEP_TIME_IDX)
    return (
        seconds - NTP_JAN_1970,
        round(1000000 * fraction / NTP_SECONDS_FRAC),
    )


class PcapWriter:  # pylint:disable=too-few-public-methods
    """Write ZEP packets as a pcap stream, readable by Wireshark.

    By default, each ZEP packet is in a UDP datagram to port 17754, that
    Wireshark decodes as ZEP (channel, RSSI, LQI) then 802.15.4. With raw,
    only the 802.15.4 frame is written.
    """

    def __init__(self, out: BinaryIO, raw: bool = False) -> None:
        self.out = out
        self.raw = raw
        link = LINKTYPE_IEEE802_15_4 if raw else LINKTYPE_ETHERNET
        self.out.write(
            struct.pack(
                "=LHHlLLL",
                0xA1B2C3D4,  # magic, native byte order
                2,  # version 2.4
                4,
                0,  # timestamps in UTC
                0,  # accuracy
                0xFFFF,  # snapshot length
                link,
            )
        )
        self.out.flush()

    def write(self, packet: bytes) -> None:
        """Write one ZEP packet, flushed: Wireshark reads it live."""
        if len(packet) < ZEP_HDR_LEN:
            return
        t_s, t_us = zep_timestamp(packet)
        frame = packet[ZEP_HDR_LEN:] if self.raw else self._udp(packet)
        self.out.write(struct.pack("=LLLL", t_s, t_us, len(frame), len(frame)))
        self.out.write(frame)
        self.out.flush()

    @staticmethod
    def _udp(packet: bytes) -> bytes:
        udp = struct.pack("!HHHH", ZEP_PORT, ZEP_PORT, 8 + len(packet), 0)
        ip_len = 20 + len(udp) + len(packet)
        fields = [
            0x45,
            0,
            ip_len,
            0,
            0x4000,
            0xFF,
            0x11,
            0,
            LOCALHOST,
            LOCALHOST,
        ]
        ip_hdr = struct.pack("!BBHHHBBHLL", *fields)
        fields[7] = ip_checksum(ip_hdr)
        ip_hdr = struct.pack("!BBHHHBBHLL", *fields)
        return ETH_HDR + ip_hdr + udp + packet
