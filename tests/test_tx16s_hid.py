# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic USB reports; no radio writes or physical hardware in CI."""

import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from dcsctl.adapters import tx16s_hid as hid
from dcsctl.cli import main
from dcsctl.core.errors import InvalidInputError, IoError
from dcsctl.core.tx16s import AXES, DESCRIPTOR, decode


def report(values: list[int], buttons: int = 0, battery: int = 50) -> bytes:
    return (
        b"".join(v.to_bytes(2, "little") for v in values)
        + buttons.to_bytes(4, "little")
        + bytes([battery])
    )


@given(st.lists(st.integers(0, 2048), min_size=7, max_size=7), st.integers(0, (1 << 26) - 1))
def test_every_axis_and_button_round_trips(values: list[int], buttons: int) -> None:
    decoded = decode(report(values, buttons))
    assert [decoded[a] for a in AXES] == values
    assert decoded["buttons"] == buttons


@pytest.mark.parametrize(
    "data",
    [
        b"",
        bytes(18),
        bytes(20),
        report([2049] * 7),
        report([0] * 7, 1 << 26),
        report([0] * 7, battery=101),
    ],
)
def test_malformed_reports_refused(data: bytes) -> None:
    with pytest.raises(InvalidInputError):
        decode(data)


class FakeHid:
    descriptor = DESCRIPTOR
    data = report([0, 100, 200, 300, 400, 500, 2048], 1 << 25)
    closed = 0
    reads = 0
    now = 0.0

    def enumerate(self, vendor: int, product: int) -> list[dict[str, Any]]:
        assert (vendor, product) == (0x1209, 0x4F54)
        return [
            {"path": b"test", "usage_page": 1, "usage": 4},
            {"path": b"other", "usage_page": 1, "usage": 2},
        ]

    def device(self) -> "FakeHid":
        return self

    def open_path(self, path: bytes) -> None:
        assert path == b"test"

    def get_report_descriptor(self) -> bytes:
        return self.descriptor

    def read(self, length: int, timeout: int) -> bytes:
        assert length == 64
        assert 0 < timeout <= 1000
        self.reads += 1
        self.now += timeout / 1000
        return self.data

    def close(self) -> None:
        self.closed += 1


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeHid:
    api = FakeHid()
    monkeypatch.setattr(hid, "_api", lambda: api)
    monkeypatch.setattr("dcsctl.adapters.tx16s_hid.time.monotonic", lambda: api.now)
    return api


def test_enumeration_snapshot_and_sample(fake: FakeHid) -> None:
    (device,) = hid.devices()
    assert device["axes"] == list(AXES)
    assert fake.reads == 0
    assert hid.snapshot(device["id"])["slider1"] == 2048
    recording = hid.sample(device["id"], "rx", 0.25, "rest")
    assert recording.rest == recording.sweep == (300, 300, 300)
    assert (recording.logical_min, recording.logical_max) == (0, 2048)
    assert fake.closed == 3


def test_wrong_descriptor_never_reads(fake: FakeHid) -> None:
    fake.descriptor = DESCRIPTOR[:-1]
    with pytest.raises(InvalidInputError, match="layout"):
        hid.devices()
    assert fake.reads == 0
    assert fake.closed == 1


def test_timeout_unknown_and_invalid_sample(fake: FakeHid) -> None:
    identifier = hid.devices()[0]["id"]
    fake.data = b""
    with pytest.raises(IoError, match="1 second"):
        hid.snapshot(identifier)
    with pytest.raises(IoError, match="captured"):
        hid.sample(identifier, "slider1", 0.2, "sweep")
    assert fake.closed == 3
    with pytest.raises(InvalidInputError, match="not found"):
        hid.snapshot("unknown")
    with pytest.raises(InvalidInputError, match="Invalid HID"):
        hid.sample(identifier, "rx", float("nan"), "sweep")


def test_hid_cli(
    fake: FakeHid,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    monkeypatch.setattr("dcsctl.cli.capabilities.require", lambda *_: None)
    assert main(["devices", "list", "--backend", "tx16s-hid", "--json"]) == 0
    identifier = json.loads(capsys.readouterr().out)["result"]["devices"][0]["id"]
    assert main(["devices", "read", "--device", identifier, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["result"]["values"]["rx"] == 300
    output = tmp_path / "capture.json"
    assert (
        main(
            [
                "axis",
                "sample",
                "--device",
                identifier,
                "--axis",
                "slider1",
                "--seconds",
                "0.1",
                "--output",
                str(output),
            ]
        )
        == 0
    )
    assert json.loads(output.read_text())["sweep"] == [2048]
