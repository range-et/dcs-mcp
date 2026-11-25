# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only transport tests with scripted sockets and time; never connect to DCS."""

import socket

import pytest

from dcsctl.adapters import dcs_runtime as rt
from dcsctl.core.dcsbios import FRAME_SYNC
from dcsctl.core.errors import InvalidInputError


class FakeSocket:
    def __init__(self, packets: list[bytes | Exception]) -> None:
        self.packets = iter(packets)
        self.closed = False
        self.now = 0.0
        self.timeouts: list[float] = []
        self.options: list[tuple[int, int, int | bytes]] = []
        self.bound: tuple[str, int] | None = None
        self.bind_error = False

    def setsockopt(self, level: int, option: int, value: int | bytes) -> None:
        self.options.append((level, option, value))

    def bind(self, address: tuple[str, int]) -> None:
        if self.bind_error:
            raise OSError("bind failed")
        self.bound = address

    def settimeout(self, timeout: float) -> None:
        self.timeouts.append(timeout)

    def recv(self, size: int) -> bytes:
        assert size == 65535
        self.now += self.timeouts[-1]
        value = next(self.packets, TimeoutError())
        if isinstance(value, Exception):
            raise value
        return value

    def close(self) -> None:
        self.closed = True


def wire(value: bytes = b"AB") -> bytes:
    return FRAME_SYNC + b"\x00\x00\x02\x00" + value + FRAME_SYNC


def connect(monkeypatch: pytest.MonkeyPatch, fake: FakeSocket) -> None:
    def tcp(address: tuple[str, int], timeout: float) -> FakeSocket:
        assert address == ("127.0.0.1", 7778)
        assert 0 < timeout <= 5
        return fake

    monkeypatch.setattr("dcsctl.adapters.dcs_runtime.socket.create_connection", tcp)
    monkeypatch.setattr("dcsctl.adapters.dcs_runtime.socket.socket", lambda *args: fake)
    monkeypatch.setattr("dcsctl.adapters.dcs_runtime.time.monotonic", lambda: fake.now)


def test_tcp_partial_reads_timeout_and_eof(monkeypatch: pytest.MonkeyPatch) -> None:
    data = wire()
    fake = FakeSocket([data[:2], TimeoutError(), data[2:7], data[7:], b""])
    connect(monkeypatch, fake)
    memory, frames = rt.read_dcsbios(10, "tcp")
    assert frames == 1
    assert memory.string((0, 2)) == "AB"
    assert fake.closed
    assert fake.now < 10  # EOF stops immediately
    assert fake.bound is None


def test_transport_stops_on_confirming_observation(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeSocket([wire(), OSError("must not consume later packet")])
    connect(monkeypatch, fake)
    memory, frames = rt.read_dcsbios(10, "tcp", lambda m: m.string((0, 2)) == "AB")
    assert frames == 1
    assert memory.string((0, 2)) == "AB"
    assert fake.closed


def test_tcp_eof_does_not_commit_incomplete_update(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeSocket([wire()[:-4], b""])
    connect(monkeypatch, fake)
    memory, frames = rt.read_dcsbios(2, "tcp")
    assert frames == 0
    assert memory.u16(0) is None
    assert fake.closed


def test_udp_reuses_default_multicast_route_and_empty_datagram_is_not_eof(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeSocket([b"", wire(), TimeoutError()])
    connect(monkeypatch, fake)
    memory, frames = rt.read_dcsbios(1.2)
    assert frames == 1
    assert memory.string((0, 2)) == "AB"
    assert fake.bound == ("", 5010)
    assert fake.options == [
        (socket.SOL_SOCKET, socket.SO_REUSEADDR, 1),
        (
            socket.IPPROTO_IP,
            socket.IP_ADD_MEMBERSHIP,
            socket.inet_aton("239.255.50.10") + b"\0" * 4,
        ),
    ]
    assert fake.timeouts == pytest.approx([0.5, 0.5, 0.2])
    assert fake.now == pytest.approx(1.2)
    assert fake.closed


@pytest.mark.parametrize("bind_error", [False, True])
def test_socket_is_closed_on_setup_or_receive_error(
    monkeypatch: pytest.MonkeyPatch,
    bind_error: bool,
) -> None:
    fake = FakeSocket([OSError("receive failed")])
    fake.bind_error = bind_error
    connect(monkeypatch, fake)
    with pytest.raises(OSError, match="failed"):
        rt.read_dcsbios(1)
    assert fake.closed


@pytest.mark.parametrize("seconds", [0, -1, 61, float("nan"), float("inf")])
def test_duration_rejected_before_socket_creation(
    monkeypatch: pytest.MonkeyPatch,
    seconds: float,
) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("invalid input reached socket creation")

    monkeypatch.setattr("dcsctl.adapters.dcs_runtime.socket.socket", forbidden)
    monkeypatch.setattr("dcsctl.adapters.dcs_runtime.socket.create_connection", forbidden)
    with pytest.raises(InvalidInputError):
        rt.read_dcsbios(seconds)


def test_unknown_transport_is_rejected() -> None:
    with pytest.raises(InvalidInputError):
        rt.read_dcsbios(1, "typo")


def test_bad_frame_does_not_prevent_later_valid_frame(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeSocket([FRAME_SYNC + b"bad" + wire(), b""])
    connect(monkeypatch, fake)
    memory, frames = rt.read_dcsbios(2, "tcp")
    assert frames == 1
    assert memory.string((0, 2)) == "AB"


def test_connect_time_is_part_of_read_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeSocket([])
    connect(monkeypatch, fake)

    def slow_connect(address: tuple[str, int], timeout: float) -> FakeSocket:
        assert timeout == 0.25
        fake.now = 0.25
        return fake

    monkeypatch.setattr("dcsctl.adapters.dcs_runtime.socket.create_connection", slow_connect)
    memory, frames = rt.read_dcsbios(0.25, "tcp")
    assert frames == 0
    assert memory.u16(0) is None
    assert fake.timeouts == []
    assert fake.closed
