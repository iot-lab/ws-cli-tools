# -*- coding:utf-8 -*-
"""iotlabwscli parser for Websocket cli."""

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

import argparse
import asyncio
import base64
import json
import os
import sys
import urllib.error
import urllib.request
from collections import defaultdict
from collections.abc import Callable
from typing import Optional
from urllib.parse import urlparse

from iotlabcli import auth, helpers, rest
from iotlabcli.parser import common
from iotlabcli.parser.common import _get_experiment_nodes_list

import iotlabwscli
from iotlabwscli.shell import run_shell
from iotlabwscli.sniffer import SNIFFER_NODES, sniff
from iotlabwscli.websocket import Connection, Session, connections_list, start

WS_MAX_CONNECTIONS = 10


def parse_options() -> argparse.ArgumentParser:
    """Parse command line option."""
    parser = argparse.ArgumentParser()
    common.add_auth_arguments(parser, False)
    common.add_output_formatter(parser)
    # nodes list or exclude list
    common.add_nodes_selection_list(parser)
    parser.add_argument(
        "-v", "--version", action="version", version=iotlabwscli.__version__
    )
    common.add_expid_arg(parser)
    parser.add_argument(
        "--verbose", action="store_true", help="Set verbose output"
    )
    return parser


def _check_nodes_list(nodes_list: list[str]) -> int:
    node_dict = defaultdict(list)

    for node in nodes_list:
        _node, _site = node.split(".")[:2]
        node_dict[_site].append(_node)

    ret = 0
    for site, nodes in node_dict.items():
        if len(nodes) > WS_MAX_CONNECTIONS:
            print(
                f"Too much nodes requested ({len(nodes)}) for site {site}, "
                f"{WS_MAX_CONNECTIONS} are allowed at maximum for each site."
            )
            ret += 1
    return ret


def _authorization(user: str | None, secret: str | None) -> str:
    """Authorization header value: Bearer for a personal token, Basic for
    a password."""
    if isinstance(secret, rest.Token):
        return f"Bearer {secret}"
    credentials = base64.b64encode(f"{user}:{secret}".encode()).decode()
    return f"Basic {credentials}"


def get_session(
    opts: argparse.Namespace,
) -> tuple[rest.Api, Session] | None:
    """API and websocket session of the experiment, None without token."""
    user, passwd = auth.get_user_credentials(opts.username, opts.password)
    api = rest.Api(user, passwd)
    exp_id = helpers.get_current_experiment(api, opts.experiment_id)

    # Fetch token from API
    host = urlparse(api.url).netloc
    api_url = f"https://{host}/api/experiments/{exp_id}/token"
    request = urllib.request.Request(
        api_url,
        headers={
            "Authorization": _authorization(user, passwd),
            "Content-Type": "application/json",
        },
    )

    try:
        with urllib.request.urlopen(request) as response:
            token_response = response.read()
    except urllib.error.HTTPError as exc:
        print(f"Failed to fetch token from API: {exc}", file=sys.stderr)
        return None

    token = json.loads(token_response.decode())["token"]
    return api, Session(host, exp_id, user, token)


def experiment_nodes(
    api: rest.Api, session: Session, opts: argparse.Namespace
) -> list[str]:
    """Nodes selected with -l/-e, all the nodes of the experiment else."""
    nodes = common.list_nodes(
        api, session.exp_id, opts.nodes_list, opts.exclude_nodes_list
    )
    # Only if nodes_list or exclude_nodes_list is not specify (nodes = [])
    if not nodes:
        nodes = _get_experiment_nodes_list(api, session.exp_id)
    return nodes


def parse_and_run(opts: argparse.Namespace) -> Optional[int]:
    """Parse namespace 'opts' object and execute M3 fw update action."""
    api_session = get_session(opts)
    if api_session is None:
        return 1
    api, session = api_session
    nodes = experiment_nodes(api, session, opts)

    # Drop A8 nodes
    nodes = [node for node in nodes if not node.startswith("a8")]

    if not nodes:
        return 1

    if _check_nodes_list(nodes) > 0:
        return 1

    return start(session, nodes)


def shell_parser() -> argparse.ArgumentParser:
    """Parser of iotlab-ws-shell."""
    parser = argparse.ArgumentParser(
        description="Shell on the open Linux of a node of the experiment "
        "(a8-1 on node-a8-1, rpi3-1 on node-rpi3-1, the PoE Linux nodes "
        "such as jetson-nano-1), in the terminal. Every key goes to the "
        "shell; exit the shell to quit.",
    )
    common.add_auth_arguments(parser, False)
    parser.add_argument(
        "-v", "--version", action="version", version=iotlabwscli.__version__
    )
    common.add_expid_arg(parser)
    parser.add_argument(
        "node",
        help="node of the experiment, as a8-1.grenoble[.iot-lab.info] or "
        "jetson-nano-1.saclay",
    )
    return parser


def run_shell_opts(opts: argparse.Namespace) -> int:
    """Run the shell of the node of opts."""
    connections = connections_list(Session("", 0, "", ""), [opts.node])
    if not connections:
        raise ValueError(f"invalid node {opts.node!r}, expected <node>.<site>")
    api_session = get_session(opts)
    if api_session is None:
        return 1
    _, session = api_session
    return run_shell(
        Connection(session, connections[0].site, connections[0].node)
    )


def sniffer_parser() -> argparse.ArgumentParser:
    """Parser of iotlab-ws-sniffer."""
    parser = argparse.ArgumentParser(
        description="Radio sniffer of the nodes as a pcap stream, for "
        "Wireshark: iotlab-ws-sniffer | wireshark -k -i -. The nodes need "
        "a monitoring profile with the radio in sniffer mode.",
    )
    common.add_auth_arguments(parser, False)
    common.add_nodes_selection_list(parser)
    parser.add_argument(
        "-v", "--version", action="version", version=iotlabwscli.__version__
    )
    common.add_expid_arg(parser)
    parser.add_argument(
        "-o",
        "--output",
        default="-",
        help="pcap file, - for stdout (default)",
    )
    parser.add_argument(
        "-r",
        "--raw",
        action="store_true",
        help="only the 802.15.4 frames, without the ZEP encapsulation "
        "(channel, RSSI, LQI)",
    )
    return parser


def run_sniffer_opts(opts: argparse.Namespace) -> int:
    """Write the sniffer of the nodes of opts."""
    api_session = get_session(opts)
    if api_session is None:
        return 1
    api, session = api_session
    nodes = [
        node
        for node in experiment_nodes(api, session, opts)
        if node.startswith(SNIFFER_NODES)
    ]
    if not nodes:
        print("No node with a radio sniffer", file=sys.stderr)
        return 1
    if _check_nodes_list(nodes) > 0:
        return 1
    connections = connections_list(session, nodes)
    try:
        if opts.output == "-":
            packets = asyncio.run(
                sniff(connections, sys.stdout.buffer, opts.raw)
            )
        else:
            with open(opts.output, "wb") as out:
                packets = asyncio.run(sniff(connections, out, opts.raw))
    except BrokenPipeError:
        # Wireshark closed: not an error. stdout is closed quietly.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    print(f"{packets} packets", file=sys.stderr)
    return 0


def _run_command(
    function: Callable[[argparse.Namespace], int],
    parser: argparse.ArgumentParser,
    args: list[str],
) -> None:
    """Run a command, exit with its status. Unlike common.main_cli, the
    result is not printed: stdout is the terminal or the pcap stream."""
    try:
        with common.catch_missing_auth_cli():
            status = function(parser.parse_args(args))
    except urllib.error.HTTPError as err:
        print(err, file=sys.stderr)
        status = 1
    except (IOError, ValueError) as err:
        parser.error(str(err))
    except KeyboardInterrupt:
        status = 130
    sys.exit(status)


def main(args: Optional[list[str]] = None) -> None:
    """Websocket client cli parser."""
    args = args or sys.argv[1:]  # required for easy testing.
    parser = parse_options()
    common.main_cli(parse_and_run, parser, args)


def main_shell(args: Optional[list[str]] = None) -> None:
    """iotlab-ws-shell: shell on the open Linux of a node."""
    _run_command(run_shell_opts, shell_parser(), args or sys.argv[1:])


def main_sniffer(args: Optional[list[str]] = None) -> None:
    """iotlab-ws-sniffer: radio sniffer of the nodes as pcap."""
    _run_command(run_sniffer_opts, sniffer_parser(), args or sys.argv[1:])
