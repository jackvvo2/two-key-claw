from __future__ import annotations

from pathlib import Path
from server.db import Store
from server.token_broker import TokenBroker


class FakeClock:
    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _make_broker(tmp_path: Path) -> tuple[TokenBroker, FakeClock]:
    store = Store(tmp_path / "tkc.db", tmp_path / "audit.jsonl")
    clock = FakeClock()
    return TokenBroker(store=store, ttl_seconds=60, secret=b"test-secret-key", clock=clock), clock


def test_single_use_and_replay_blocked(tmp_path: Path) -> None:
    broker, _clock = _make_broker(tmp_path)
    minted = broker.mint(draft_id="draft_dispute_oat", action="/api/dispute")

    first = broker.verify_and_consume(
        token=minted["token"],
        idempotency_key=minted["idempotency_key"],
        expected_action="/api/dispute",
        expected_draft_id="draft_dispute_oat",
    )
    assert first.ok is True
    assert first.http_status == 200

    replay = broker.verify_and_consume(
        token=minted["token"],
        idempotency_key=minted["idempotency_key"],
        expected_action="/api/dispute",
        expected_draft_id="draft_dispute_oat",
    )
    assert replay.ok is False
    assert replay.http_status == 409
    assert replay.code == "replay_blocked"


def test_expiry_after_60s_with_injected_clock(tmp_path: Path) -> None:
    broker, clock = _make_broker(tmp_path)
    minted = broker.mint(draft_id="draft_reply_pastry", action="/api/reply")

    clock.advance(61.0)
    res = broker.verify_and_consume(
        token=minted["token"],
        idempotency_key=minted["idempotency_key"],
        expected_action="/api/reply",
        expected_draft_id="draft_reply_pastry",
    )
    assert res.ok is False
    assert res.http_status == 403
    assert res.code == "token_expired"


def test_action_and_draft_mismatch_and_missing(tmp_path: Path) -> None:
    broker, _clock = _make_broker(tmp_path)
    minted = broker.mint(draft_id="draft_dispute_oat", action="/api/dispute")

    missing = broker.verify_and_consume(None, None, "/api/dispute")
    assert missing.http_status == 403
    assert missing.code == "missing_approval"

    wrong_action = broker.verify_and_consume(
        token=minted["token"],
        idempotency_key=minted["idempotency_key"],
        expected_action="/api/order",
        expected_draft_id="draft_dispute_oat",
    )
    assert wrong_action.http_status == 403
    assert wrong_action.code == "token_mismatch"

    wrong_draft = broker.verify_and_consume(
        token=minted["token"],
        idempotency_key=minted["idempotency_key"],
        expected_action="/api/dispute",
        expected_draft_id="draft_reply_pastry",
    )
    assert wrong_draft.http_status == 403
    assert wrong_draft.code == "token_mismatch"
