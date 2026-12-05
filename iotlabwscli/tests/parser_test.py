# -*- coding: utf-8 -*-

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

"""Tests for iotlabwscli.parser module."""

import base64
import json
import os
import tempfile
import urllib.error
from unittest.mock import MagicMock, Mock, patch

from iotlabcli import auth

import iotlabwscli.parser
from iotlabwscli.parser import urlparse
from iotlabwscli.websocket import Connection, Session

from .iotlabwscli_mock import MainMock

real_credentials = auth.get_user_credentials

# pylint: disable=too-many-public-methods
# pylint: disable=too-few-public-methods


@patch("iotlabwscli.parser.start")
@patch("iotlabcli.parser.common.list_nodes")
@patch("urllib.request.urlopen")
class TestParser(MainMock):
    """Test websocket cli main parser."""

    _nodes = ["m3-1.saclay.iot-lab.info", "m3-2.saclay.iot-lab.info"]

    def _mock_urlopen(self, urlopen, token="token"):
        """Configure urlopen mock to return a valid token response."""
        expected_json = json.dumps({"token": token})
        ctx = MagicMock()
        ctx.__enter__.return_value.read.return_value = expected_json.encode()
        urlopen.return_value = ctx

    def test_main_start(self, urlopen, list_nodes, start):
        """Run the parser.main."""
        start.return_value = 0
        self._mock_urlopen(urlopen)

        args = ["-l", "saclay,m3,1"]
        list_nodes.return_value = [self._nodes[0]]
        iotlabwscli.parser.main(args)
        list_nodes.assert_called_with(self.api, 123, [[self._nodes[0]]], None)
        expected_session = Session(
            urlparse(self.api.url).netloc, 123, "username", "token"
        )
        start.assert_called_with(expected_session, [self._nodes[0]])

    def test_main_start_empty(self, urlopen, list_nodes, start):
        """Run the parser.main."""

        start.return_value = 0
        list_nodes.return_value = []
        self._mock_urlopen(urlopen)

        exp_info_res = {
            "items": [{"network_address": node} for node in self._nodes]
        }
        with patch.object(
            self.api, "get_experiment_info", Mock(return_value=exp_info_res)
        ):
            iotlabwscli.parser.main([])
            list_nodes.assert_called_with(self.api, 123, None, None)
            expected_session = Session(
                urlparse(self.api.url).netloc, 123, "username", "token"
            )
            start.assert_called_with(expected_session, self._nodes)

    def test_main_start_no_node(self, urlopen, list_nodes, start):
        """Run the parser.main."""

        start.return_value = 0
        list_nodes.return_value = []
        self._mock_urlopen(urlopen)
        exp_info_res = {"items": []}

        with patch.object(
            self.api, "get_experiment_info", Mock(return_value=exp_info_res)
        ):
            iotlabwscli.parser.main([])
            list_nodes.assert_called_with(self.api, 123, None, None)
            assert start.call_count == 0

    def test_main_fetch_failed(self, urlopen, list_nodes, start):
        # pylint:disable=no-self-use
        """Run the parser.main."""
        urlopen.side_effect = urllib.error.HTTPError(
            url="", code=403, msg="Forbidden", hdrs=None, fp=None
        )
        iotlabwscli.parser.main([])
        assert list_nodes.call_count == 0
        assert start.call_count == 0

    def test_main_too_many_nodes(self, urlopen, list_nodes, start):
        """Reject when a site has more nodes than WS_MAX_CONNECTIONS."""
        self._mock_urlopen(urlopen)
        # 11 nodes on the same site — exceeds WS_MAX_CONNECTIONS (10)
        list_nodes.return_value = [
            f"m3-{i}.saclay.iot-lab.info" for i in range(1, 12)
        ]
        iotlabwscli.parser.main([])
        assert start.call_count == 0


@patch("urllib.request.urlopen")
class TestShellSnifferParser(MainMock):
    """iotlab-ws-shell and iotlab-ws-sniffer commands."""

    _nodes = [
        "m3-1.grenoble.iot-lab.info",
        "a8-1.grenoble.iot-lab.info",
        "rpi3-1.grenoble.iot-lab.info",
    ]

    @staticmethod
    def _mock_urlopen(urlopen, token="token"):
        ctx = MagicMock()
        ctx.__enter__.return_value.read.return_value = json.dumps(
            {"token": token}
        ).encode()
        urlopen.return_value = ctx

    def _session(self):
        return Session(urlparse(self.api.url).netloc, 123, "username", "token")

    def _exit_status(self, main, args):
        with self.assertRaises(SystemExit) as exc:
            main(args)
        return exc.exception.code

    @patch("iotlabwscli.parser.run_shell")
    def test_shell(self, run_shell, urlopen):
        """The shell of the node runs, its status is the exit status."""
        self._mock_urlopen(urlopen)
        run_shell.return_value = 3
        status = self._exit_status(
            iotlabwscli.parser.main_shell, ["a8-1.grenoble.iot-lab.info"]
        )
        assert status == 3
        run_shell.assert_called_with(
            Connection(self._session(), "grenoble", "a8-1")
        )

    @patch("iotlabwscli.parser.run_shell")
    def test_shell_errors(self, run_shell, urlopen):
        """Invalid node, token refused, interrupted shell."""
        # Not a node of a site
        with self.assertRaises(SystemExit):
            iotlabwscli.parser.main_shell(["a8-1"])
        assert urlopen.call_count == 0

        urlopen.side_effect = urllib.error.HTTPError(
            url="", code=403, msg="Forbidden", hdrs=None, fp=None
        )
        status = self._exit_status(
            iotlabwscli.parser.main_shell, ["a8-1.grenoble"]
        )
        assert status == 1
        assert run_shell.call_count == 0

        run_shell.side_effect = KeyboardInterrupt
        urlopen.side_effect = None
        self._mock_urlopen(urlopen)
        assert (
            self._exit_status(iotlabwscli.parser.main_shell, ["a8-1.grenoble"])
            == 130
        )

    @patch("iotlabwscli.parser.run_shell")
    def test_shell_api_error(self, run_shell, urlopen):
        """An HTTP error of the API exits with status 1."""
        urlopen.side_effect = urllib.error.HTTPError(
            url="", code=500, msg="Error", hdrs=None, fp=None
        )
        with patch(
            "iotlabwscli.parser.get_session", side_effect=urlopen.side_effect
        ):
            status = self._exit_status(
                iotlabwscli.parser.main_shell, ["a8-1.grenoble"]
            )
        assert status == 1
        assert run_shell.call_count == 0

    @patch("iotlabwscli.parser.sniff")
    @patch("iotlabcli.parser.common.list_nodes")
    def test_sniffer(self, list_nodes, sniff, urlopen):
        """Only the nodes with a sniffer, pcap on stdout."""
        self._mock_urlopen(urlopen)
        list_nodes.return_value = []
        sniff.return_value = 0
        exp_info = {"items": [{"network_address": n} for n in self._nodes]}
        with (
            patch.object(
                self.api, "get_experiment_info", Mock(return_value=exp_info)
            ),
            patch("sys.stdout") as stdout,
        ):
            status = self._exit_status(iotlabwscli.parser.main_sniffer, [])
        assert status == 0
        connections, out, raw = sniff.call_args[0]
        # Only the nodes with a sniffer
        assert [c.node for c in connections] == ["m3-1", "a8-1"]
        assert out is stdout.buffer
        assert raw is False

    @patch("iotlabwscli.parser.sniff")
    @patch("iotlabcli.parser.common.list_nodes")
    def test_sniffer_file(self, list_nodes, sniff, urlopen):
        """The pcap is written to a file, in raw mode."""
        self._mock_urlopen(urlopen)
        list_nodes.return_value = [self._nodes[0]]
        sniff.return_value = 0
        with tempfile.TemporaryDirectory() as tmpdir:
            output = os.path.join(tmpdir, "out.pcap")
            status = self._exit_status(
                iotlabwscli.parser.main_sniffer,
                ["-l", "grenoble,m3,1", "-o", output, "--raw"],
            )
            assert os.path.exists(output)
        assert status == 0
        assert sniff.call_args[0][2] is True

    @patch("iotlabwscli.parser.sniff")
    @patch("iotlabcli.parser.common.list_nodes")
    def test_sniffer_errors(self, list_nodes, sniff, urlopen):
        """No sniffer node, too many nodes, token refused."""
        self._mock_urlopen(urlopen)
        list_nodes.return_value = [self._nodes[2]]
        assert self._exit_status(iotlabwscli.parser.main_sniffer, []) == 1

        list_nodes.return_value = [
            f"m3-{i}.grenoble.iot-lab.info" for i in range(1, 12)
        ]
        assert self._exit_status(iotlabwscli.parser.main_sniffer, []) == 1
        assert sniff.call_count == 0

        urlopen.side_effect = urllib.error.HTTPError(
            url="", code=403, msg="Forbidden", hdrs=None, fp=None
        )
        assert self._exit_status(iotlabwscli.parser.main_sniffer, []) == 1

    @patch("iotlabwscli.parser.sniff")
    @patch("iotlabcli.parser.common.list_nodes")
    def test_sniffer_broken_pipe(self, list_nodes, sniff, urlopen):
        """Wireshark closing the pipe is not an error."""
        self._mock_urlopen(urlopen)
        list_nodes.return_value = [self._nodes[0]]
        sniff.side_effect = BrokenPipeError
        with patch("os.dup2") as dup2, patch("sys.stdout"):
            status = self._exit_status(iotlabwscli.parser.main_sniffer, [])
        assert status == 0
        dup2.assert_called_once()


JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c2VybmFtZSJ9.c2lnbmF0dXJl"


@patch("iotlabwscli.parser.start")
@patch("iotlabcli.parser.common.list_nodes")
@patch("urllib.request.urlopen")
class TestAuthorization(MainMock):
    """Authorization header of the call fetching the websocket token."""

    def _authorization(self, urlopen, args, rc_content=None):
        """Authorization header sent with the given rc file content."""
        ctx = MagicMock()
        ctx.__enter__.return_value.read.return_value = json.dumps(
            {"token": "token"}
        ).encode()
        urlopen.return_value = ctx
        with tempfile.TemporaryDirectory() as tmpdir:
            rc_file = os.path.join(tmpdir, "iotlabrc")
            if rc_content is not None:
                with open(rc_file, "w") as rc:
                    rc.write(rc_content)
            with (
                patch("iotlabcli.auth.get_user_credentials", real_credentials),
                patch("iotlabcli.auth.RC_FILE", rc_file),
                patch.dict(os.environ, {"IOTLAB_TOKEN": ""}),
            ):
                iotlabwscli.parser.main(args)
        return urlopen.call_args[0][0].get_header("Authorization")

    @staticmethod
    def _b64(text):
        return base64.b64encode(text.encode()).decode()

    def test_token_in_rc_file(self, urlopen, list_nodes, start):
        """A personal token of the rc file is sent as a Bearer."""
        start.return_value = 0
        list_nodes.return_value = ["m3-1.saclay.iot-lab.info"]
        header = self._authorization(
            urlopen, ["-l", "saclay,m3,1"], f"username:{self._b64(JWT)}"
        )
        assert header == f"Bearer {JWT}"

    def test_password_in_rc_file(self, urlopen, list_nodes, start):
        """A password of the rc file is sent as a Basic."""
        start.return_value = 0
        list_nodes.return_value = ["m3-1.saclay.iot-lab.info"]
        header = self._authorization(
            urlopen, ["-l", "saclay,m3,1"], f"username:{self._b64('pass')}"
        )
        assert header == f"Basic {self._b64('username:pass')}"

    def test_options(self, urlopen, list_nodes, start):
        """The -u and -p options are sent as a Basic."""
        start.return_value = 0
        list_nodes.return_value = ["m3-1.saclay.iot-lab.info"]
        header = self._authorization(
            urlopen,
            ["-u", "other", "-p", "secret", "-l", "saclay,m3,1"],
            f"username:{self._b64(JWT)}",
        )
        assert header == f"Basic {self._b64('other:secret')}"

    def test_login_option_asks_the_password_once(
        self, urlopen, list_nodes, start
    ):
        """-u alone: the password asked once, sent as a Basic."""
        start.return_value = 0
        list_nodes.return_value = ["m3-1.saclay.iot-lab.info"]
        with patch("getpass.getpass", return_value="asked") as getpass:
            header = self._authorization(
                urlopen,
                ["-u", "other", "-l", "saclay,m3,1"],
                f"username:{self._b64(JWT)}",
            )
        assert header == f"Basic {self._b64('other:asked')}"
        assert getpass.call_count == 1
