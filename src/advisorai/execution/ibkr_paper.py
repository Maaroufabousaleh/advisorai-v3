"""IBKR Paper venue profile preparation and an offline contract test double.

Code-side preparation only (roadmap I8, credential packet P4). This module:

* validates a paper-only IBKR connection profile (loopback host, a paper
  socket port, a numeric client id, mode exactly ``paper``) built from the
  four non-secret ``IBKR_PAPER_*`` names of ``CredentialScope.IBKR_PAPER``;
* provides :class:`OfflineIbkrPaperContractDouble`, a clearly labelled
  **test double only** for adapter-contract tests.

It contains no IBKR client, opens no socket, and makes no network call. The
Gateway/TWS login (username, password, 2FA) stays inside IB Gateway and is
never represented here. A real IBKR route still requires the pinned
NautilusTrader IB adapter qualification against a paper Gateway; nothing in
this module is that adapter and the double has **no order capability** —
every transport method fails closed.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import ClassVar, NoReturn

IBKR_PAPER_ENV_NAMES: tuple[str, ...] = (
    "IBKR_PAPER_HOST",
    "IBKR_PAPER_PORT",
    "IBKR_PAPER_CLIENT_ID",
    "IBKR_PAPER_MODE",
)
IBKR_PAPER_MODE = "paper"
IBKR_PAPER_ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
IBKR_PAPER_GATEWAY_PORT = 4002
IBKR_PAPER_TWS_PORT = 7497
IBKR_PAPER_PORTS = frozenset({IBKR_PAPER_GATEWAY_PORT, IBKR_PAPER_TWS_PORT})
IBKR_LIVE_GATEWAY_PORT = 4001
IBKR_LIVE_TWS_PORT = 7496
IBKR_LIVE_PORTS = frozenset({IBKR_LIVE_GATEWAY_PORT, IBKR_LIVE_TWS_PORT})

_DECIMAL_INTEGER = re.compile(r"^[0-9]+$")


class IbkrPaperProfileError(ValueError):
    """An IBKR connection profile is missing, malformed, or not paper-only."""


class IbkrPaperContractDoubleError(RuntimeError):
    """The offline IBKR contract double was asked to act like a real venue."""


def _parse_decimal(value: str, name: str) -> int:
    text = value.strip()
    if not _DECIMAL_INTEGER.fullmatch(text):
        raise IbkrPaperProfileError(f"{name} must be a decimal integer")
    return int(text, 10)


@dataclass(frozen=True, slots=True)
class IbkrPaperProfile:
    """Validated paper-only IBKR connection profile (non-secret values only).

    Fail-closed by construction: a non-loopback host, a live or otherwise
    non-paper socket port, a negative/non-integer client id, or any mode
    other than exactly ``paper`` is refused.
    """

    host: str
    port: int
    client_id: int
    mode: str = IBKR_PAPER_MODE

    def __post_init__(self) -> None:
        if not isinstance(self.mode, str) or self.mode.strip().lower() != IBKR_PAPER_MODE:
            raise IbkrPaperProfileError(
                "IBKR paper profile mode must be exactly 'paper'; live mode is refused"
            )
        object.__setattr__(self, "mode", IBKR_PAPER_MODE)
        if (
            not isinstance(self.host, str)
            or self.host.strip().lower() not in IBKR_PAPER_ALLOWED_HOSTS
        ):
            raise IbkrPaperProfileError(
                "IBKR paper profile host must be a loopback host "
                f"({', '.join(sorted(IBKR_PAPER_ALLOWED_HOSTS))}); "
                "non-loopback and live hosts are refused"
            )
        object.__setattr__(self, "host", self.host.strip().lower())
        if isinstance(self.port, bool) or not isinstance(self.port, int):
            raise IbkrPaperProfileError("IBKR paper profile port must be an integer")
        if self.port in IBKR_LIVE_PORTS:
            raise IbkrPaperProfileError(
                f"IBKR live port {self.port} is refused; a paper profile requires "
                f"a paper port ({IBKR_PAPER_GATEWAY_PORT} Gateway or "
                f"{IBKR_PAPER_TWS_PORT} TWS)"
            )
        if self.port not in IBKR_PAPER_PORTS:
            raise IbkrPaperProfileError(
                f"IBKR paper profile port must be {IBKR_PAPER_GATEWAY_PORT} "
                f"(Gateway paper) or {IBKR_PAPER_TWS_PORT} (TWS paper)"
            )
        if isinstance(self.client_id, bool) or not isinstance(self.client_id, int):
            raise IbkrPaperProfileError("IBKR paper profile client_id must be an integer")
        if self.client_id < 0:
            raise IbkrPaperProfileError("IBKR paper profile client_id cannot be negative")

    @classmethod
    def from_scoped_values(cls, values: Mapping[str, str]) -> IbkrPaperProfile:
        """Build a profile from exactly one scope's resolved values.

        The caller must pass only ``CredentialResolver.resolve(
        CredentialScope.IBKR_PAPER)`` output. Any key outside the four
        ``IBKR_PAPER_*`` names is refused (names only in the error), and any
        missing or empty required name fails closed.
        """

        if not isinstance(values, Mapping):
            raise IbkrPaperProfileError("IBKR paper profile values must be a mapping")
        unexpected = sorted(set(values) - set(IBKR_PAPER_ENV_NAMES))
        if unexpected:
            raise IbkrPaperProfileError(
                "IBKR paper profile values contain names outside the "
                f"IBKR_PAPER scope: {', '.join(unexpected)}"
            )
        missing = [
            name
            for name in IBKR_PAPER_ENV_NAMES
            if not isinstance(values.get(name), str) or not values[name].strip()
        ]
        if missing:
            raise IbkrPaperProfileError(
                f"IBKR paper profile is missing required name(s): {', '.join(missing)}"
            )
        return cls(
            host=values["IBKR_PAPER_HOST"],
            port=_parse_decimal(values["IBKR_PAPER_PORT"], "IBKR_PAPER_PORT"),
            client_id=_parse_decimal(values["IBKR_PAPER_CLIENT_ID"], "IBKR_PAPER_CLIENT_ID"),
            mode=values["IBKR_PAPER_MODE"],
        )


class OfflineIbkrPaperContractDouble:
    """Offline IBKR adapter-contract TEST DOUBLE — not a venue adapter.

    For contract tests only: it satisfies the structural
    :class:`~advisorai.execution.native.NativeTransport` surface so tests can
    prove the paper profile composes with ``NativeVenueAdapter``, while
    guaranteeing no order capability. Every transport method fails closed
    with :class:`IbkrPaperContractDoubleError`; it opens no socket, sends no
    request, and must never be wired into session/runtime composition.
    """

    is_offline_contract_double: ClassVar[bool] = True
    network_enabled: ClassVar[bool] = False
    order_capability: ClassVar[bool] = False

    def __init__(self, profile: IbkrPaperProfile) -> None:
        if not isinstance(profile, IbkrPaperProfile):
            raise TypeError("offline IBKR contract double requires a validated IbkrPaperProfile")
        self.profile = profile

    def _refuse(self, method: str) -> NoReturn:
        raise IbkrPaperContractDoubleError(
            f"OfflineIbkrPaperContractDouble.{method} refused: this is an offline "
            "contract test double only, with no network and no order capability"
        )

    def submit_order(self, payload: Mapping[str, object]) -> Mapping[str, object]:
        return self._refuse("submit_order")

    def query_order(self, *, client_order_id: str) -> Mapping[str, object] | None:
        return self._refuse("query_order")

    def list_open_orders(self) -> Sequence[Mapping[str, object]]:
        return self._refuse("list_open_orders")

    def cancel_order(self, *, client_order_id: str) -> Mapping[str, object]:
        return self._refuse("cancel_order")

    def fetch_account_snapshot(self) -> Mapping[str, object]:
        return self._refuse("fetch_account_snapshot")

    def __repr__(self) -> str:
        return (
            "OfflineIbkrPaperContractDouble("
            f"host={self.profile.host!r}, port={self.profile.port!r}, "
            f"client_id={self.profile.client_id!r}, mode='paper', "
            "network_enabled=False, order_capability=False)"
        )


__all__ = [
    "IBKR_LIVE_GATEWAY_PORT",
    "IBKR_LIVE_PORTS",
    "IBKR_LIVE_TWS_PORT",
    "IBKR_PAPER_ALLOWED_HOSTS",
    "IBKR_PAPER_ENV_NAMES",
    "IBKR_PAPER_GATEWAY_PORT",
    "IBKR_PAPER_MODE",
    "IBKR_PAPER_PORTS",
    "IBKR_PAPER_TWS_PORT",
    "IbkrPaperContractDoubleError",
    "IbkrPaperProfile",
    "IbkrPaperProfileError",
    "OfflineIbkrPaperContractDouble",
]
