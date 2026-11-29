"""Shared test hosts: with PYTHONPATH naming this folder, every bind(port 0) of a test's Python takes a free port in
EFS_PORT_RANGE (default 18900-18999), so tests/k33_daemons.py hands its daemons listener ports in that range."""
import os
import random
import socket

_low, _high = map(int, os.environ.get('EFS_PORT_RANGE', '18900-18999').split('-'))
_Socket = socket.socket


class _RangeSocket(_Socket):
    def bind(self, address):
        if not (isinstance(address, tuple) and len(address) >= 2 and address[1] == 0):
            return super().bind(address)
        for port in random.sample(range(_low, _high + 1), _high - _low + 1):
            try:
                return super().bind((address[0], port, *address[2:]))
            except OSError as e:
                last = e
        raise last


socket.socket = _RangeSocket
