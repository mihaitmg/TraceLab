"""The in-GDB extension's handshake, against a fake ``gdb`` module."""

from __future__ import annotations

from unittest.mock import ANY

from tracelab.gdb.ext import PROTOCOL

from .fake_gdb import FakeGdb, load_extension


def test_hello_reports_protocol_and_layout(fake_gdb: FakeGdb) -> None:
    ext = load_extension(fake_gdb)
    reply = ext.call("-tracelab-hello")
    assert reply == {
        "protocol": PROTOCOL,
        "gdb_version": "15.1",
        "python_version": ANY,
        "pointer_size": 8,
        "little_endian": True,
    }


def test_every_command_replies_with_one_json_string(fake_gdb: FakeGdb) -> None:
    ext = load_extension(fake_gdb)
    reply = ext.commands["-tracelab-hello"].invoke([])
    assert list(reply) == ["json"]
    assert isinstance(reply["json"], str)
    assert reply["json"].isascii()
