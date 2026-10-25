Websocket CLI Tools
===================

|PyPI| |CI| |Codecov|

**Websocket CLI Tools** provides a set of commands for interacting remotely and
easily with IoT-Lab nodes using the Websosket protocol.

**Websocket CLI Tools** can be used in conjunction with the
`IoT-Lab CLI Tools <https://github.com/iot-lab/cli-tools>`_ commands like
`iotlab-auth` and `iotlab-experiment`.

Installation:
-------------

You need python `pip <https://pip.pypa.io/en/stable/>`_.
To install ws-cli-tools, use pip (or pip3 for Python 3)::

    $ pip install iotlabwscli --user

Example:
--------

Start an experiment, wait for it to be ready and connect to the serial port:

.. code-block::

    $ iotlab-experiment submit -d 120 -l saclay,m3,1,tutorial_m3.elf
    {
        "id": 65535
    }
    $ iotlab-experiment wait
    Waiting that experiment 65535 gets in state Running
    "Running"
    $ iotlab-ws
    Using custom api_url: https://www.iot-lab.info/rest/
    Connected to m3-1.saclay

    h
    m3-1.saclay:
    m3-1.saclay:
    m3-1.saclay: IoT-LAB Simple Demo program
    m3-1.saclay: Type command
    m3-1.saclay: 	h:	print this help
    m3-1.saclay: 	t:	temperature measure
    m3-1.saclay: 	l:	luminosity measure
    m3-1.saclay: 	p:	pressure measure
    m3-1.saclay: 	u:	print node uid
    m3-1.saclay: 	d:	read current date using control_node
    m3-1.saclay: 	s:	send a radio packet
    m3-1.saclay: 	b:	send a big radio packet
    m3-1.saclay: 	e:	toggle leds blinking
    m3-1.saclay:
    e
    m3-1.saclay: cmd >
    m3-1.saclay: leds > off
    m3-1.saclay:
    l
    m3-1.saclay: cmd > Luminosity measure: 2.4414062 lux
    m3-1.saclay:
    ^CExiting
    0

Shell on an open Linux node:
----------------------------

``iotlab-ws-shell`` opens a root shell on the open Linux of a node of the
experiment, in the local terminal, without an SSH key: ``a8-1`` runs its
Linux on ``node-a8-1``, ``rpi3-1`` on ``node-rpi3-1``, a PoE Linux node
(``jetson-nano-1``, ``node-custom-7``) is its own Linux. Every key goes to the shell, Ctrl-C included; exit the shell to
quit. The exit status of the shell is the exit status of the command:

.. code-block::

    $ iotlab-ws-shell a8-1.grenoble
    root@node-a8-1:~# uname -m
    armv7l
    root@node-a8-1:~# exit

Radio sniffer in Wireshark:
---------------------------

``iotlab-ws-sniffer`` writes the radio sniffer of the nodes as a pcap
stream, to pipe in Wireshark. The nodes need a monitoring profile with the
radio in sniffer mode. The packets are ZEP in UDP (port 17754): Wireshark
shows the channel, RSSI and LQI, then the 802.15.4 frame; ``--raw`` only
writes the 802.15.4 frames.

.. code-block::

    $ iotlab-ws-sniffer -l grenoble,m3,1-2 | wireshark -k -i -
    $ iotlab-ws-sniffer -o capture.pcap

The sniffer of a node accepts one client at a time, as the serial: it
can't be read while a ``sniffer_aggregator`` of the SSH frontend reads it,
and the other way round.

Tests:
------

``tox -e e2e`` runs the clients against the iot-lab-websocket service
(installed from GitHub, or ``IOTLABWEBSOCKET=../iot-lab-websocket``), with
a local SSH server and sniffer; -r after a change of the service.

.. |PyPI| image:: https://badge.fury.io/py/iotlabwscli.svg
   :target: https://badge.fury.io/py/iotlabwscli
   :alt: PyPI package status

.. |CI| image:: https://github.com/iot-lab/ws-cli-tools/workflows/CI/badge.svg
   :target: https://github.com/iot-lab/ws-cli-tools/actions?query=workflow%3ACI+branch%3Amaster
   :alt: CI status

.. |Codecov| image:: https://codecov.io/gh/iot-lab/ws-cli-tools/branch/master/graph/badge.svg
   :target: https://codecov.io/gh/iot-lab/ws-cli-tools/branch/master
   :alt: Codecov coverage status
