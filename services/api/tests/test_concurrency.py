"""Uniqueness races surface as 409/replay, never raw 500s.

Real races are timing-dependent, so these tests fail the first flush that
carries the raced model type (simulating the unique-constraint violation
the losing transaction would hit) and assert the API-level outcome.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.jobs.worker import _claim_one, enqueue, run_once
from app.models import Article, Draft, JobOutbox, Ticket, Workspace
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


def _fail_flush_once_for(monkeypatch, model):
    orig = Session.flush
    state = {"done": False}

    def flaky(self, objects=None, **kwargs):
        if not state["done"] and any(isinstance(obj, model) for obj in self.new):
            state["done"] = True
            raise IntegrityError("simulated race", {}, Exception("simulated"))
        return orig(self, objects, **kwargs)

    monkeypatch.setattr(Session, "flush", flaky)


def _setup():
    make_workspace("ws-a", "Workspace A")
    user = make_user(unique_email("op"), "ws-a", "operator", groups=["support"])
    return login_client(user.email), user


def _ticket_payload(external_id="race-1"):
    return {
        "tickets": [
            {
                "external_id": external_id,
                "revision": 1,
                "subject": "Dispatch question",
                "body_redacted": "How long does dispatch take?",
                "locale": "en",
                "group_ids": ["support"],
                "topic": "shipping",
                "urgency": "normal",
                "requester_ref": "req-1",
            }
        ]
    }


def test_workspace_slug_race_is_409(monkeypatch):
    _, _ = _setup()
    user = make_user(unique_email("maker"), "ws-a", "operator")
    client = login_client(user.email)
    _fail_flush_once_for(monkeypatch, Workspace)
    resp = client.post(
        "/api/v1/workspaces",
        json={"name": "Raced", "slug": "raced-ws"},
        headers=csrf_headers(client),
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["code"] == "conflict"


def test_ticket_import_race_rolls_back_and_retries(monkeypatch):
    client, _ = _setup()
    payload = _ticket_payload()
    _fail_flush_once_for(monkeypatch, Ticket)
    raced = client.post("/api/v1/tickets/import", json=payload, headers=csrf_headers(client))
    assert raced.status_code == 409, raced.text
    assert client.get("/api/v1/tickets").json()["items"] == []
    retry = client.post("/api/v1/tickets/import", json=payload, headers=csrf_headers(client))
    assert retry.status_code == 200, retry.text
    assert retry.json()["imported"] == 1


def test_article_create_race_is_409(monkeypatch):
    client, _ = _setup()
    body = {
        "source_id": "race-article",
        "title": "Raced article",
        "body": SHIPPING_BODY,
        "group_ids": ["support"],
    }
    _fail_flush_once_for(monkeypatch, Article)
    raced = client.post("/api/v1/articles", json=body, headers=csrf_headers(client))
    assert raced.status_code == 409, raced.text
    retry = client.post("/api/v1/articles", json=body, headers=csrf_headers(client))
    assert retry.status_code == 201, retry.text


def test_draft_generation_key_race_is_409_then_retryable(monkeypatch):
    client, _ = _setup()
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
    ).json()
    client.post(
        f"/api/v1/articles/{created['id']}/publish",
        json={"version_id": created["versions"][0]["id"]},
        headers={**csrf_headers(client), "If-Match": str(created["revision"])},
    )
    client.post(
        "/api/v1/tickets/import", json=_ticket_payload("race-draft"), headers=csrf_headers(client)
    )
    ticket_id = client.get("/api/v1/tickets").json()["items"][0]["id"]
    key = uuid.uuid4().hex
    _fail_flush_once_for(monkeypatch, Draft)
    raced = client.post(
        f"/api/v1/tickets/{ticket_id}/drafts",
        json={"mode": "lexical"},
        headers={**csrf_headers(client), "Idempotency-Key": key},
    )
    assert raced.status_code == 409, raced.text
    retry = client.post(
        f"/api/v1/tickets/{ticket_id}/drafts",
        json={"mode": "lexical"},
        headers={**csrf_headers(client), "Idempotency-Key": key},
    )
    assert retry.status_code == 202, retry.text
    with SessionLocal() as db:
        while run_once(db):
            pass


def test_worker_claims_are_exclusive_and_reclaim_expired():
    with SessionLocal() as db:
        first = enqueue(db, "fixture.ping", {}, workspace_id="ws-x", idempotency_key="claim-1")
        second = enqueue(db, "fixture.ping", {}, workspace_id="ws-x", idempotency_key="claim-2")
        db.commit()
        first_id, second_id = first.id, second.id

    with SessionLocal() as db_a, SessionLocal() as db_b:
        claimed_a = _claim_one(db_a)
        claimed_b = _claim_one(db_b)
        assert claimed_a is not None and claimed_a.id == first_id
        assert claimed_a.attempts == 1
        assert claimed_b is not None and claimed_b.id == second_id
        # Both claimed: nothing else is due for a third worker.
        with SessionLocal() as db_c:
            assert _claim_one(db_c) is None

    # An expired lease is reclaimable exactly once more.
    with SessionLocal() as db:
        job = db.get(JobOutbox, first_id)
        assert job is not None
        job.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
    with SessionLocal() as db:
        reclaimed = _claim_one(db)
        assert reclaimed is not None and reclaimed.id == first_id
        assert reclaimed.attempts == 2


def test_job_idempotency_key_unique_index_enforced():
    with SessionLocal() as db:
        winner = enqueue(db, "fixture.ping", {}, idempotency_key="dup-key")
        db.commit()
        winner_id = winner.id
    # Sequential duplicate returns the winner instead of inserting.
    with SessionLocal() as db:
        again = enqueue(db, "fixture.ping", {}, idempotency_key="dup-key")
        db.commit()
        assert again.id == winner_id
    # The database itself rejects a second row with the same key.
    with SessionLocal() as db:
        db.add(JobOutbox(kind="fixture.ping", payload={}, idempotency_key="dup-key"))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
        else:
            raise AssertionError("unique index accepted a duplicate idempotency key")
    # Empty keys are exempt from the partial index.
    with SessionLocal() as db:
        enqueue(db, "fixture.ping", {})
        enqueue(db, "fixture.ping", {})
        db.commit()
