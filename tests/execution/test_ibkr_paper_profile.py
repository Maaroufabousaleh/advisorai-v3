"""IBKR Paper scope/profile preparation tests (roadmap I8, packet P4).

Synthetic values only. Proves the ``IBKR_PAPER`` scope is isolated from every
other scope, the paper-only profile validation fail-closes (live mode, live
port, non-loopback host), and the offline contract double composes with
``NativeVenueAdapter`` while having no order capability. No network call and
no IBKR account is involved.
"""

from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from advisorai.config import (
    CREDENTIAL_SCOPES,
    KNOWN_ENV_NAMES,
    CredentialResolver,
    CredentialScope,
    CredentialScopeError,
)
from advisorai.contracts import ExecutionPlan, Order
from advisorai.execution import (
    IBKR_PAPER_ENV_NAMES,
    IbkrPaperContractDoubleError,
    IbkrPaperProfile,
    IbkrPaperProfileError,
    NativeVenueAdapter,
    OfflineIbkrPaperContractDouble,
)

_SYNTHETIC_VALUES = {
    "IBKR_PAPER_HOST": "127.0.0.1",
    "IBKR_PAPER_PORT": "4002",
    "IBKR_PAPER_CLIENT_ID": "7101",
    "IBKR_PAPER_MODE": "paper",
    # Neighbouring scopes that must never leak into (or out of) IBKR_PAPER.
    "ADVISORAI_VENUE_API_SECRET": "synthetic-paper-venue-secret",
    "ADVISORAI_LLM_API_KEY": "synthetic-direct-llm-secret",
    "BLS_API_KEY": "synthetic-bls-secret",
    "EIA_API_KEY": "synthetic-eia-secret",
    "DERIBIT_API_SECRET": "synthetic-deribit-secret",
}


def _resolver() -> CredentialResolver:
    return CredentialResolver.from_mapping(dict(_SYNTHETIC_VALUES))


def _valid_values(**overrides: str) -> dict[str, str]:
    values = {name: _SYNTHETIC_VALUES[name] for name in IBKR_PAPER_ENV_NAMES}
    values.update(overrides)
    return values


def _order(btc_usdt, timestamp) -> Order:
    plan = ExecutionPlan(
        created_at=timestamp,
        risk_decision_id=uuid4(),
        target_portfolio_id=uuid4(),
        policy_version="risk-v1",
        instructions=("passive_limit",),
        expires_at=timestamp + timedelta(minutes=5),
    )
    return Order(
        parent_intent_id=uuid4(),
        execution_plan_id=plan.artifact_id,
        instrument=btc_usdt,
        side="buy",
        quantity=Decimal("1"),
        order_type="limit",
        price=Decimal("100"),
        time_in_force="GTC",
        idempotency_key=f"intent-{uuid4()}",
    )


def test_ibkr_paper_scope_is_names_only_and_disjoint_from_every_other_scope():
    scope_names = CREDENTIAL_SCOPES[CredentialScope.IBKR_PAPER]

    assert scope_names == frozenset(IBKR_PAPER_ENV_NAMES)
    assert scope_names <= KNOWN_ENV_NAMES
    for other_scope, other_names in CREDENTIAL_SCOPES.items():
        if other_scope is not CredentialScope.IBKR_PAPER:
            assert scope_names.isdisjoint(other_names), other_scope


def test_ibkr_paper_scope_resolves_only_its_own_synthetic_names():
    resolver = _resolver()

    resolved = resolver.resolve(CredentialScope.IBKR_PAPER)

    assert resolved == {name: _SYNTHETIC_VALUES[name] for name in IBKR_PAPER_ENV_NAMES}
    assert resolver.available_names(CredentialScope.IBKR_PAPER) == tuple(
        sorted(IBKR_PAPER_ENV_NAMES)
    )
    assert resolver.get(CredentialScope.IBKR_PAPER, "IBKR_PAPER_PORT") == "4002"
    # No neighbouring scope sees an IBKR name or value, and vice versa.
    for other_scope in (
        CredentialScope.PAPER_VENUE,
        CredentialScope.DIRECT_LLM,
        CredentialScope.BLS_PUBLIC_DATA,
        CredentialScope.EIA_PUBLIC_DATA,
        CredentialScope.PAPER_VENUE_DERIBIT,
    ):
        other = resolver.resolve(other_scope)
        assert not (set(other) & set(IBKR_PAPER_ENV_NAMES))
        assert not (set(other.values()) & set(resolved.values()))
    with pytest.raises(CredentialScopeError, match="not allowlisted"):
        resolver.get(CredentialScope.IBKR_PAPER, "ADVISORAI_VENUE_API_SECRET")
    with pytest.raises(CredentialScopeError, match="not allowlisted"):
        resolver.get(CredentialScope.PAPER_VENUE, "IBKR_PAPER_HOST")
    with pytest.raises(CredentialScopeError, match="single credential scope"):
        resolver.resolve(None)
    with pytest.raises(CredentialScopeError, match="unknown credential scope"):
        resolver.resolve("all")
    assert "synthetic-bls-secret" not in repr(resolver)


def test_ibkr_paper_profile_accepts_gateway_and_tws_paper_ports():
    for port in ("4002", "7497"):
        profile = IbkrPaperProfile.from_scoped_values(_valid_values(IBKR_PAPER_PORT=port))
        assert profile.host == "127.0.0.1"
        assert profile.port == int(port)
        assert profile.client_id == 7101
        assert profile.mode == "paper"
    # The real path: one-scope resolve feeds the profile builder directly.
    profile = IbkrPaperProfile.from_scoped_values(_resolver().resolve(CredentialScope.IBKR_PAPER))
    assert profile.port == 4002


@pytest.mark.parametrize("mode", ["live", "LIVE", "Live", "real", "production"])
def test_ibkr_paper_profile_refuses_any_non_paper_mode(mode):
    with pytest.raises(IbkrPaperProfileError, match="mode must be exactly 'paper'"):
        IbkrPaperProfile.from_scoped_values(_valid_values(IBKR_PAPER_MODE=mode))


@pytest.mark.parametrize("mode", [" Paper ", "PAPER", "paper ", ""])
def test_ibkr_paper_profile_refuses_paper_mode_variants(mode):
    with pytest.raises(IbkrPaperProfileError, match="mode must be exactly 'paper'"):
        IbkrPaperProfile(host="127.0.0.1", port=4002, client_id=7101, mode=mode)


@pytest.mark.parametrize("mode", [" Paper ", "PAPER", "paper "])
def test_ibkr_paper_profile_refuses_paper_mode_variants_from_scoped_values(mode):
    with pytest.raises(IbkrPaperProfileError, match="mode must be exactly 'paper'"):
        IbkrPaperProfile.from_scoped_values(_valid_values(IBKR_PAPER_MODE=mode))


@pytest.mark.parametrize("port", ["4001", "7496"])
def test_ibkr_paper_profile_refuses_live_ports(port):
    with pytest.raises(IbkrPaperProfileError, match="live port .* is refused"):
        IbkrPaperProfile.from_scoped_values(_valid_values(IBKR_PAPER_PORT=port))
    with pytest.raises(IbkrPaperProfileError, match="live port"):
        IbkrPaperProfile(host="127.0.0.1", port=int(port), client_id=7101)


@pytest.mark.parametrize("port", ["0", "443", "4002.0", "abc", "40_02", "+4002"])
def test_ibkr_paper_profile_refuses_non_paper_or_malformed_ports(port):
    with pytest.raises(IbkrPaperProfileError):
        IbkrPaperProfile.from_scoped_values(_valid_values(IBKR_PAPER_PORT=port))


@pytest.mark.parametrize(
    "host", ["8.8.8.8", "api.ibkr.com", "192.168.1.10", "10.0.0.5", "example.com"]
)
def test_ibkr_paper_profile_refuses_non_loopback_and_live_hosts(host):
    with pytest.raises(IbkrPaperProfileError, match="loopback"):
        IbkrPaperProfile.from_scoped_values(_valid_values(IBKR_PAPER_HOST=host))


@pytest.mark.parametrize("client_id", ["-1", "1.5", "abc", "71_01"])
def test_ibkr_paper_profile_refuses_malformed_client_id(client_id):
    with pytest.raises(IbkrPaperProfileError, match="decimal integer"):
        IbkrPaperProfile.from_scoped_values(_valid_values(IBKR_PAPER_CLIENT_ID=client_id))


@pytest.mark.parametrize("missing", IBKR_PAPER_ENV_NAMES)
def test_ibkr_paper_profile_fails_closed_when_a_name_is_missing(missing):
    values = _valid_values()
    del values[missing]
    with pytest.raises(IbkrPaperProfileError, match="missing required"):
        IbkrPaperProfile.from_scoped_values(values)


def test_ibkr_paper_profile_refuses_values_outside_its_scope():
    values = _valid_values()
    values["ADVISORAI_VENUE_API_SECRET"] = "synthetic-paper-venue-secret"
    with pytest.raises(IbkrPaperProfileError, match="outside the IBKR_PAPER scope"):
        IbkrPaperProfile.from_scoped_values(values)


def test_offline_contract_double_has_no_order_capability(btc_usdt, timestamp):
    profile = IbkrPaperProfile.from_scoped_values(_valid_values())
    double = OfflineIbkrPaperContractDouble(profile)

    assert double.is_offline_contract_double is True
    assert double.network_enabled is False
    assert double.order_capability is False

    # It composes structurally with the native venue adapter port...
    # strict_venue=False: the BTC fixture instrument carries a different venue
    # label; venue-label rejection is covered by the native adapter tests.
    adapter = NativeVenueAdapter(
        venue="ibkr-paper", environment="paper", transport=double, strict_venue=False
    )
    # ...but submitting through it fails closed instead of placing an order.
    with pytest.raises(IbkrPaperContractDoubleError, match="offline.*no order capability"):
        adapter.submit(_order(btc_usdt, timestamp))
    with pytest.raises(IbkrPaperContractDoubleError, match="no network"):
        double.query_order(client_order_id="synthetic")
    with pytest.raises(IbkrPaperContractDoubleError, match="no network"):
        double.list_open_orders()
    with pytest.raises(IbkrPaperContractDoubleError, match="no network"):
        double.cancel_order(client_order_id="synthetic")
    with pytest.raises(IbkrPaperContractDoubleError, match="no network"):
        double.fetch_account_snapshot()
    with pytest.raises(IbkrPaperContractDoubleError, match="no network"):
        double.submit_order({"client_order_id": "synthetic"})
