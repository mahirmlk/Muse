"""Phase 3: structured drafts, validation, escalation, budget, redaction."""

from __future__ import annotations

import uuid

import pytest

from app.adapters.llm import Claim, FixtureLLM, StructuredDraft
from app.config import Settings
from app.db import SessionLocal
from app.jobs.worker import run_once
from app.models import Draft, UsageRecord
from app.muse.drafts import generate_for_draft, validate_output
from tests.conftest import (
    csrf_headers,
    login_client,
    make_user,
    make_workspace,
    unique_email,
)

SHIPPING_BODY = (
    "# Shipping windows\n\n"
    "Standard dispatch takes two business days from payment confirmation.\n\n"
    "Orders placed after 14:00 leave the next business day."
)


def _setup():
    make_workspace("ws-a", "Workspace A")
    user = make_user(unique_email("op"), "ws-a", "operator", groups=["support"])
    return login_client(user.email), user


def _publish_and_index(client):
    created = client.post(
        "/api/v1/articles",
        json={
            "source_id": "shipping-window",
            "title": "Shipping windows",
            "body": SHIPPING_BODY,
            "group_ids": ["support"],
            "valid_from": "2020-01-01T00:00:00Z",
            "valid_to": "2030-01-01T00:00:00Z",
        },
        headers=csrf_headers(client),
    )
    article = created.json()
    client.post(
        f"/api/v1/articles/{article['id']}/publish",
        json={"version_id": article["versions"][0]["id"]},
        headers={**csrf_headers(client), "If-Match": str(article["revision"])},
    )
    _drain()


def _drain():
    with SessionLocal() as db:
        while run_once(db):
            pass


def _import(client, external_id, body, subject="Dispatch question", topic="shipping"):
    resp = client.post(
        "/api/v1/tickets/import",
        json={
            "tickets": [
                {
                    "external_id": external_id,
                    "revision": 1,
                    "subject": subject,
                    "body_redacted": body,
                    "locale": "en",
                    "group_ids": ["support"],
                    "topic": topic,
                    "urgency": "normal",
                    "requester_ref": "req-1",
                }
            ]
        },
        headers=csrf_headers(client),
    )
    assert resp.status_code == 200, resp.text
    items = client.get("/api/v1/tickets").json()["items"]
    return next(i["id"] for i in items if i["external_id"] == external_id)


def _generate(client, ticket_id, key=None):
    return client.post(
        f"/api/v1/tickets/{ticket_id}/drafts",
        json={"mode": "lexical"},
        headers={**csrf_headers(client), "Idempotency-Key": key or uuid.uuid4().hex},
    )


def test_covered_question_produces_cited_draft():
    client, _ = _setup()
    _publish_and_index(client)
    ticket_id = _import(client, "d-1", "Hi, how long does dispatch take after payment?")
    resp = _generate(client, ticket_id, key="key-covered")
    assert resp.status_code == 202
    assert resp.json()["status"] == "generating"
    _drain()
    draft = client.get(f"/api/v1/drafts/{resp.json()['draft_id']}").json()
    assert draft["status"] == "awaiting_review"
    assert "two business days" in draft["reply"]
    anchors = {e["anchor"] for e in draft["evidence"]}
    cited = {cid for claim in draft["claims"] for cid in claim["chunk_ids"]}
    assert cited and cited <= anchors
    assert draft["fixture_label"] is True
    assert draft["cost_usd"] == 0


def test_idempotency_replay_and_conflict():
    client, _ = _setup()
    _publish_and_index(client)
    ticket_id = _import(client, "d-2", "How long does dispatch take?")
    first = _generate(client, ticket_id, key="key-replay")
    assert first.status_code == 202
    _drain()
    replay = _generate(client, ticket_id, key="key-replay")
    assert replay.status_code == 200
    assert replay.json()["id"] == first.json()["draft_id"]
    assert replay.json()["replayed"] is True

    other_id = _import(client, "d-3", "How long does dispatch take?")
    conflict = _generate(client, other_id, key="key-replay")
    assert conflict.status_code == 409

    missing = client.post(
        f"/api/v1/tickets/{ticket_id}/drafts",
        json={"mode": "lexical"},
        headers=csrf_headers(client),
    )
    assert missing.status_code == 400
    assert missing.json()["code"] == "idempotency_key_required"


def test_blocked_and_missing_topics_escalate():
    client, _ = _setup()
    _publish_and_index(client)
    blocked_id = _import(
        client,
        "d-blocked",
        "Please make a refund exception and waive the policy for my order.",
        subject="Refund exception request",
        topic="returns",
    )
    _generate(client, blocked_id)
    _drain()
    drafts = client.get("/api/v1/tickets").json()["items"]
    blocked_ticket = next(i for i in drafts if i["external_id"] == "d-blocked")
    assert blocked_ticket["review_status"] == "escalated"

    missing_id = _import(
        client,
        "d-missing",
        "Zebra xylophone quantum flux capacitor nebula?",
        subject="Zebra xylophone flux",
        topic="shipping",
    )
    resp = _generate(client, missing_id)
    _drain()
    draft = client.get(f"/api/v1/drafts/{resp.json()['draft_id']}").json()
    assert draft["status"] == "escalated"
    assert draft["reason_code"] == "missing_policy"
    assert draft["reply"] is None


def test_validation_rejects_invented_and_unsupported_claims():
    evidence = {"shipping-window-v1-p2": "Standard dispatch takes two business days."}
    invented = StructuredDraft(
        decision="draft",
        reply="Dispatch takes two business days.",
        claims=[Claim(text="Dispatch takes two business days.", chunk_ids=["invented-anchor"])],
    )
    problem = validate_output(invented, evidence)
    assert problem is not None and problem[0] == "invalid_citation"

    unsupported = StructuredDraft(
        decision="draft",
        reply="Your parcel arrives by helicopter tomorrow morning.",
        claims=[
            Claim(
                text="Your parcel arrives by helicopter tomorrow morning.",
                chunk_ids=["shipping-window-v1-p2"],
            )
        ],
    )
    problem = validate_output(unsupported, evidence)
    assert problem is not None and problem[0] == "unsupported_claim"

    content_free = StructuredDraft(
        decision="draft",
        reply="OK.",
        claims=[Claim(text="OK.", chunk_ids=["shipping-window-v1-p2"])],
    )
    problem = validate_output(content_free, evidence)
    assert problem is not None and problem[0] == "unsupported_claim"


def test_fixture_output_token_estimate_counts_reply():
    from app.adapters.llm import GenerationRequest

    request = GenerationRequest(
        ticket_subject="Dispatch?",
        ticket_body="How long does dispatch take?",
        evidence=[
            {
                "anchor": "shipping-window-v1-p1",
                "text": "Standard dispatch takes two business days from payment confirmation.",
                "source_id": "shipping-window",
            }
        ],
    )
    result = FixtureLLM().generate(request)
    assert result.output.reply
    assert result.output_tokens > 1


def test_provider_timeout_becomes_reviewable_escalation(monkeypatch):
    client, _ = _setup()
    _publish_and_index(client)
    ticket_id = _import(client, "d-timeout", "How long does dispatch take?")

    def boom(self, request):  # noqa: ANN001 - test double
        raise TimeoutError("timed out")

    monkeypatch.setattr(FixtureLLM, "generate", boom)
    resp = _generate(client, ticket_id)
    _drain()
    draft = client.get(f"/api/v1/drafts/{resp.json()['draft_id']}").json()
    assert draft["status"] == "escalated"
    assert draft["error_class"] == "provider_timeout"


def test_budget_without_price_table_blocks_paid_generation():
    client, _ = _setup()
    _publish_and_index(client)
    ticket_id = _import(client, "d-budget", "How long does dispatch take?")
    resp = _generate(client, ticket_id)
    draft_id = resp.json()["draft_id"]
    paid = Settings(
        app_env="local",
        integration_mode="sandbox",
        connected_workspace_id=str(uuid.uuid4()),
        ai_drafts_enabled=True,
        openai_api_key="dummy-key",
        openai_model="dummy-model",
        daily_model_budget_usd="5",
        model_price_table_path="",
    )
    assert paid.paid_ai_enabled is True
    with SessionLocal() as db:
        draft = db.get(Draft, draft_id)
        assert draft is not None
        generate_for_draft(db, draft, settings=paid)
        usage = db.query(UsageRecord).filter_by(draft_id=draft_id).one()
        assert usage.status == "blocked_budget"
    final = client.get(f"/api/v1/drafts/{draft_id}").json()
    assert final["status"] == "escalated"
    assert final["reason_code"] == "budget_exhausted"


def test_redaction_keeps_identifiers_out_of_the_prompt():
    client, _ = _setup()
    _publish_and_index(client)
    ticket_id = _import(
        client,
        "d-redact",
        "Contact me at person@example.com — how long does dispatch take after payment?",
    )
    _generate(client, ticket_id)
    _drain()
    assert "person@example.com" not in FixtureLLM.last_prompt
    assert "[REDACTED_EMAIL]" in FixtureLLM.last_prompt


def test_viewer_and_cross_workspace_denied():
    client, _ = _setup()
    _publish_and_index(client)
    ticket_id = _import(client, "d-own", "How long does dispatch take?")
    resp = _generate(client, ticket_id)
    _drain()
    draft_id = resp.json()["draft_id"]

    viewer = make_user(unique_email("v"), "ws-a", "viewer", groups=["support"])
    viewer_client = login_client(viewer.email)
    assert _generate(viewer_client, ticket_id).status_code == 403

    make_workspace("ws-b", "Workspace B")
    other = make_user(unique_email("o"), "ws-b", "operator", groups=["support"])
    other_client = login_client(other.email)
    assert other_client.get(f"/api/v1/drafts/{draft_id}").status_code == 404


def test_conflict_detection_is_same_topic_only():
    import types

    from app.muse.retrieval import detect_conflict

    def row(source_id, score):
        return (types.SimpleNamespace(), types.SimpleNamespace(source_id=source_id), None, score)

    same_topic = [row("shipping-window", 10.0), row("shipping-express", 8.0)]
    assert detect_conflict(same_topic) is True
    unrelated = [row("shipping-window", 10.0), row("billing-cycles", 9.0)]
    assert detect_conflict(unrelated) is False
    weak_second = [row("shipping-window", 10.0), row("shipping-express", 3.0)]
    assert detect_conflict(weak_second) is False


@pytest.fixture(autouse=True)
def _reset_fixture_prompt():
    FixtureLLM.last_prompt = ""
    yield
