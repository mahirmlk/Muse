"""Phase 4: decisions, stale blocking, manual copy, Zendesk fixture sync."""

from __future__ import annotations

import uuid

from app.adapters.zendesk import check_connection, map_ticket
from app.config import Settings
from app.db import SessionLocal
from app.jobs.worker import run_once
from app.muse.zendesk_sync import FIXTURE_PATH, sync_workspace
from tests.conftest import (
    csrf_headers,
    login_client,
    make_user,
    make_workspace,
    unique_email,
    workspace_id,
)

SHIPPING_BODY = (
    "# Shipping windows\n\n"
    "Standard dispatch takes two business days from payment confirmation.\n\n"
    "Orders placed after 14:00 leave the next business day."
)


def _drain():
    with SessionLocal() as db:
        while run_once(db):
            pass


def _setup():
    make_workspace("ws-a", "Workspace A")
    user = make_user(unique_email("op"), "ws-a", "operator", groups=["support"])
    owner = make_user(unique_email("own"), "ws-a", "owner")
    return login_client(user.email), user, owner


def _publish_shipping(client):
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
    published = client.post(
        f"/api/v1/articles/{article['id']}/publish",
        json={"version_id": article["versions"][0]["id"]},
        headers={**csrf_headers(client), "If-Match": str(article["revision"])},
    )
    _drain()
    return published.json()


def _import(client, external_id, revision=1, body="How long does dispatch take after payment?"):
    resp = client.post(
        "/api/v1/tickets/import",
        json={
            "tickets": [
                {
                    "external_id": external_id,
                    "revision": revision,
                    "subject": "Dispatch question",
                    "body_redacted": body,
                    "locale": "en",
                    "group_ids": ["support"],
                    "topic": "shipping",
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


def _awaiting_draft(client, external_id="r-1"):
    ticket_id = _import(client, external_id)
    resp = client.post(
        f"/api/v1/tickets/{ticket_id}/drafts",
        json={"mode": "lexical"},
        headers={**csrf_headers(client), "Idempotency-Key": uuid.uuid4().hex},
    )
    assert resp.status_code == 202
    _drain()
    draft = client.get(f"/api/v1/drafts/{resp.json()['draft_id']}").json()
    assert draft["status"] == "awaiting_review", draft
    return draft


def _decide(client, draft, action, **extra):
    body = {"action": action, **extra}
    return client.post(
        f"/api/v1/drafts/{draft['id']}/decisions",
        json=body,
        headers={**csrf_headers(client), "If-Match": str(draft["revision"])},
    )


def test_edit_approve_then_manual_copy():
    client, _, _ = _setup()
    _publish_shipping(client)
    draft = _awaiting_draft(client)
    edited = _decide(client, draft, "edit", text="Standard dispatch takes two business days.")
    assert edited.status_code == 200, edited.text
    assert edited.json()["revision"] == draft["revision"] + 1
    assert edited.json()["text"].startswith("Standard dispatch")

    approved = _decide(client, edited.json(), "approve")
    assert approved.status_code == 200
    assert approved.json()["can_copy"] is True

    copy = client.get(f"/api/v1/drafts/{draft['id']}/copy")
    assert copy.status_code == 200
    assert copy.headers.get("cache-control") == "no-store"
    assert copy.json()["text"].startswith("Standard dispatch")
    assert "never sends" in copy.json()["instruction"]

    final = client.get(f"/api/v1/drafts/{draft['id']}").json()
    actions = [d["action"] for d in final["decisions"]]
    assert actions == ["approve", "edit"]  # newest first


def test_retired_policy_blocks_copy_and_edit():
    client, _, _ = _setup()
    article = _publish_shipping(client)
    draft = _awaiting_draft(client, "r-stale-1")
    second = _awaiting_draft(client, "r-stale-2")
    approved = _decide(client, draft, "approve")
    assert approved.status_code == 200

    fresh_article = client.get(f"/api/v1/articles/{article['id']}").json()
    retired = client.post(
        f"/api/v1/articles/{article['id']}/retire",
        json={"version_id": fresh_article["current_version_id"]},
        headers={**csrf_headers(client), "If-Match": str(fresh_article["revision"])},
    )
    assert retired.status_code == 200, retired.text

    fetched = client.get(f"/api/v1/drafts/{draft['id']}").json()
    assert fetched["stale"] is True
    copy = client.get(f"/api/v1/drafts/{draft['id']}/copy")
    assert copy.status_code == 412
    assert copy.json()["code"] == "stale_draft"

    edit_stale = _decide(client, second, "edit", text="New wording")
    assert edit_stale.status_code == 412


def test_new_ticket_revision_blocks_copy():
    client, _, _ = _setup()
    _publish_shipping(client)
    draft = _awaiting_draft(client, "r-rev-1")
    assert _decide(client, draft, "approve").status_code == 200
    _import(client, "r-rev-1", revision=2, body="Updated question about dispatch?")
    copy = client.get(f"/api/v1/drafts/{draft['id']}/copy")
    assert copy.status_code == 412


def test_decision_guards():
    client, _, _ = _setup()
    _publish_shipping(client)
    draft = _awaiting_draft(client, "r-guard-1")

    viewer = make_user(unique_email("v"), "ws-a", "viewer", groups=["support"])
    viewer_client = login_client(viewer.email)
    assert _decide(viewer_client, draft, "approve").status_code == 403

    missing = client.post(
        f"/api/v1/drafts/{draft['id']}/decisions",
        json={"action": "approve"},
        headers=csrf_headers(client),
    )
    assert missing.status_code == 428

    wrong = client.post(
        f"/api/v1/drafts/{draft['id']}/decisions",
        json={"action": "approve"},
        headers={**csrf_headers(client), "If-Match": "999"},
    )
    assert_adapter = wrong.status_code == 412
    assert assert_adapter

    no_reason = _decide(client, draft, "escalate")
    assert no_reason.status_code == 422

    ticket_id = _import(client, "r-guard-2", body="How long does dispatch take?")
    generating = client.post(
        f"/api/v1/tickets/{ticket_id}/drafts",
        json={"mode": "lexical"},
        headers={**csrf_headers(client), "Idempotency-Key": uuid.uuid4().hex},
    )
    gen_draft = client.get(f"/api/v1/drafts/{generating.json()['draft_id']}").json()
    assert gen_draft["status"] == "generating"
    assert _decide(client, gen_draft, "approve").status_code == 409


def test_zendesk_fixture_sync_replay_is_stable():
    assert FIXTURE_PATH.exists(), "fixture JSONL must ship inside the package (Docker layout)"
    client, _, owner = _setup()
    first = sync_workspace(SessionLocal(), workspace_id("ws-a"), owner.id)
    assert first["imported"] == 3
    with SessionLocal() as db:
        second = sync_workspace(db, workspace_id("ws-a"), owner.id)
    assert second["imported"] == 0
    assert second["skipped"] == 3
    listed = client.get("/api/v1/tickets?limit=100").json()["items"]
    externals = {i["external_id"] for i in listed}
    assert {"9001", "9002", "9003"} <= externals
    # Redaction on ingest: ticket 9002 carried an email address.
    ticket = next(i for i in listed if i["external_id"] == "9002")
    detail = client.get(f"/api/v1/tickets/{ticket['id']}").json()
    assert "jane@example.com" not in (detail["body"] or "")
    assert "[REDACTED_EMAIL]" in (detail["body"] or "")


def test_map_ticket_truncates_oversized_body():
    mapped = map_ticket(
        {
            "id": 42,
            "subject": "Big",
            "description": "word " * 100_000,
            "updated_at": "2026-01-01T00:00:00Z",
        }
    )
    assert mapped is not None
    assert len(mapped["body_redacted"]) <= 200_000


def test_zendesk_check_reports_missing_config():
    settings = Settings(app_env="local", integration_mode="sandbox")
    check = check_connection(settings, str(uuid.uuid4()))
    assert check.ok is False
    assert "ZENDESK_OAUTH_TOKEN" in check.missing
    assert "ZENDESK_SUBDOMAIN" in check.missing


def test_other_group_operator_cannot_read_or_decide_draft():
    client, _, _ = _setup()
    _publish_shipping(client)
    draft = _awaiting_draft(client, "r-group-1")
    outsider = make_user(unique_email("billing"), "ws-a", "operator", groups=["billing"])
    outsider_client = login_client(outsider.email)
    assert outsider_client.get(f"/api/v1/drafts/{draft['id']}").status_code == 404
    assert _decide(outsider_client, draft, "approve").status_code == 404
    # The authorised operator is unaffected.
    assert client.get(f"/api/v1/drafts/{draft['id']}").status_code == 200


def test_cross_workspace_decision_and_copy_404():
    client, _, _ = _setup()
    _publish_shipping(client)
    draft = _awaiting_draft(client, "r-xws-1")
    make_workspace("ws-b", "Workspace B")
    other = make_user(unique_email("o"), "ws-b", "operator", groups=["support"])
    other_client = login_client(other.email)
    assert _decide(other_client, draft, "approve").status_code == 404
    assert other_client.get(f"/api/v1/drafts/{draft['id']}/copy").status_code == 404
