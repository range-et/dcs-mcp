# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional read-only DCS-SRS UDP telemetry listener (default disabled, port 7082)."""

from __future__ import annotations

import json
import math
import socket
import time
from collections.abc import Callable
from typing import Any, Protocol

from pydantic import Field

from dcsctl.core.models import StrictModel

DEFAULT_SRS_HOST = "127.0.0.1"
DEFAULT_SRS_PORT = 7082
MAX_SRS_DATAGRAM_BYTES = 8192

_MODULATION_NAMES: dict[int, str] = {
    0: "AM",
    1: "FM",
    2: "INTERCOM",
    3: "DISABLED",
    4: "HAVEQUICK",
    5: "SATCOM",
    6: "MIDS",
}


class SrsRadioChannel(StrictModel):
    """Single radio slot observed from SRS RadioInfo telemetry."""

    index: int
    name: str = ""
    freq_mhz: float = 0.0
    modulation: str = "AM"
    sec_freq_mhz: float = 0.0
    encrypted: bool = False
    selected: bool = False


class SrsIffState(StrictModel):
    """Transponder / IFF snapshot from SRS RadioInfo telemetry."""

    mode1: int = -1
    mode3: int = -1
    mode4: bool = False
    ident: bool = False


class SrsRadioSnapshot(StrictModel):
    """Immutable read-only snapshot of DCS-SRS cockpit radio and IFF state."""

    unit: str = ""
    coalition: int = 0
    selected_radio: int = 0
    ptt: bool = False
    radios: tuple[SrsRadioChannel, ...] = ()
    iff: SrsIffState = Field(default_factory=SrsIffState)
    received_at: float = 0.0


class UdpSocketLike(Protocol):
    """Minimal UDP socket protocol enabling deterministic tests without port binding."""

    def setsockopt(self, level: int, optname: int, value: int) -> None: ...

    def setblocking(self, flag: bool) -> None: ...

    def bind(self, address: tuple[str, int]) -> None: ...

    def recvfrom(self, bufsize: int) -> tuple[bytes, Any]: ...

    def close(self) -> None: ...


def _to_freq_mhz(raw: object) -> float:
    if isinstance(raw, bool) or not isinstance(raw, int | float):
        return 0.0
    val = float(raw)
    if not math.isfinite(val) or val <= 0.0:
        return 0.0
    return round(val / 1_000_000.0, 4) if val >= 10_000.0 else round(val, 4)


def _to_int(raw: object, default: int) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int):
        return default
    return raw


def _to_modulation(raw: object) -> str:
    if isinstance(raw, int) and not isinstance(raw, bool):
        return _MODULATION_NAMES.get(raw, "AM")
    if isinstance(raw, str) and raw.strip():
        return raw.strip().upper()[:16]
    return "AM"


def _parse_iff(raw_iff: object) -> SrsIffState:
    if not isinstance(raw_iff, dict):
        return SrsIffState()
    mode4_raw = raw_iff.get("mode4", False)
    mode4 = bool(mode4_raw) if isinstance(mode4_raw, bool | int) else False
    ident_raw = raw_iff.get("ident")
    status_raw = raw_iff.get("status")
    ident = ident_raw if isinstance(ident_raw, bool) else status_raw == 2
    return SrsIffState(
        mode1=_to_int(raw_iff.get("mode1"), -1),
        mode3=_to_int(raw_iff.get("mode3"), -1),
        mode4=mode4,
        ident=ident,
    )


def _parse_radios(raw_radios: object, selected: int) -> tuple[SrsRadioChannel, ...]:
    if not isinstance(raw_radios, list):
        return ()
    channels: list[SrsRadioChannel] = []
    for idx, entry in enumerate(raw_radios):
        if not isinstance(entry, dict):
            continue
        freq_mhz = _to_freq_mhz(entry.get("freq"))
        name_raw = entry.get("name", "")
        name = name_raw.strip()[:64] if isinstance(name_raw, str) else ""
        mod = _to_modulation(entry.get("modulation"))
        if freq_mhz <= 0.0 and not name:
            continue
        channels.append(
            SrsRadioChannel(
                index=idx,
                name=name,
                freq_mhz=freq_mhz,
                modulation=mod,
                sec_freq_mhz=_to_freq_mhz(entry.get("secFreq")),
                encrypted=entry.get("enc") is True,
                selected=idx == selected,
            )
        )
    return tuple(channels)


def parse_srs_payload(
    payload: bytes | str,
    *,
    received_at: float = 0.0,
) -> SrsRadioSnapshot | None:
    """Parse a single SRS UDP JSON datagram into an immutable ``SrsRadioSnapshot``."""
    text = payload.decode("utf-8", errors="replace") if isinstance(payload, bytes) else payload
    try:
        parsed = json.loads(text)
    except ValueError:
        return None
    if not isinstance(parsed, dict):
        return None
    nested = parsed.get("radioInfo")
    info: dict[str, Any] = nested if isinstance(nested, dict) else parsed
    selected = _to_int(info.get("selected"), 0)
    unit_raw = info.get("unit", "")
    unit = unit_raw.strip()[:64] if isinstance(unit_raw, str) else ""
    ts = received_at if math.isfinite(received_at) else 0.0
    return SrsRadioSnapshot(
        unit=unit,
        coalition=_to_int(info.get("coalition"), 0),
        selected_radio=selected,
        ptt=info.get("ptt") is True,
        radios=_parse_radios(info.get("radios"), selected),
        iff=_parse_iff(info.get("iff")),
        received_at=ts,
    )


def format_srs_summary(snapshot: SrsRadioSnapshot | None) -> str:
    """Format a compact one-line summary of active SRS radios and IFF state."""
    if snapshot is None:
        return ""
    parts: list[str] = []
    for radio in snapshot.radios:
        if radio.freq_mhz <= 0.0:
            continue
        star = "*" if radio.selected else ""
        label = radio.name or f"R{radio.index}"
        parts.append(f"{star}{label} {radio.freq_mhz:.3f} {radio.modulation}")
    if snapshot.iff.mode3 >= 0:
        ident_tag = " IDENT" if snapshot.iff.ident else ""
        parts.append(f"IFF M3={snapshot.iff.mode3:04d}{ident_tag}")
    if snapshot.ptt:
        parts.append("PTT")
    return " | ".join(parts)


def _default_udp_socket() -> UdpSocketLike:
    return socket.socket(socket.AF_INET, socket.SOCK_DGRAM)


class SrsTelemetryListener:
    """Non-blocking read-only UDP listener for DCS-SRS telemetry (disabled until started)."""

    def __init__(
        self,
        host: str = DEFAULT_SRS_HOST,
        port: int = DEFAULT_SRS_PORT,
        *,
        socket_factory: Callable[[], UdpSocketLike] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self._socket_factory: Callable[[], UdpSocketLike] = socket_factory or _default_udp_socket
        self._clock: Callable[[], float] = clock or time.monotonic
        self._sock: UdpSocketLike | None = None
        self._latest: SrsRadioSnapshot | None = None

    @property
    def running(self) -> bool:
        """Return whether the UDP listener socket is currently bound and active."""
        return self._sock is not None

    def start(self) -> bool:
        """Bind the non-blocking UDP socket; return False cleanly on bind failure."""
        if self._sock is not None:
            return True
        sock: UdpSocketLike | None = None
        try:
            sock = self._socket_factory()
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.setblocking(False)
            sock.bind((self.host, self.port))
        except OSError:
            if sock is not None:
                sock.close()
            return False
        self._sock = sock
        return True

    def poll(self, max_packets: int = 16) -> SrsRadioSnapshot | None:
        """Drain up to ``max_packets`` queued datagrams without blocking and return latest."""
        if self._sock is None:
            return self._latest
        for _ in range(max(1, max_packets)):
            try:
                data, _addr = self._sock.recvfrom(MAX_SRS_DATAGRAM_BYTES)
            except (BlockingIOError, TimeoutError, OSError):
                break
            snap = parse_srs_payload(data, received_at=self._clock())
            if snap is not None:
                self._latest = snap
        return self._latest

    def latest(self) -> SrsRadioSnapshot | None:
        """Return the last successfully parsed SRS snapshot without reading the socket."""
        return self._latest

    def stop(self) -> None:
        """Close the UDP socket cleanly if open."""
        sock = self._sock
        self._sock = None
        if sock is not None:
            sock.close()
