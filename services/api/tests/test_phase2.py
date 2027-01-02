"""Phase 2: indexing, lexical/vector retrieval, validity+grant filtering."""

from __future__ import annotations

from sqlalchemy import select

from app.db import SessionLocal
from app.jobs.worker import run_once
from app.models import Chunk, JobOutbox
from app.muse.retrieval import build_index
from tests.conftest import (
    csrf_headers,
    login_client,
    make_user,
    make_workspace,
    unique_email,
)


def _setup(groups=None):
    make_workspace("ws-a", "Workspace A")
    user = make_user(unique_email("op"), "ws-a", "operator", groups=groups or ["support"])
    return login_client(user.email), user


def _ticket(external_id="t-1", body="How long does dispatch take after payment?"):
    return {
        "external_id": external_id,
        "revision": 1,
        "subject": "Dispatch question",
        "body_redacted": body,
        "locale": "en",
        "group_ids": ["support"],
        "topic": "shipping",
        "urgency": "normal",
        "requester_ref": "req-1",
    }


def _publish(
    client,
    source_id,
    body,
    groups=None,
    valid_from="2020-01-01T00:00:00Z",
    valid_to="2030-01-01T00:00:00Z",
):
    created = client.post(
        "/api/v1/articles",
        json={
            "source_id": source_id,
            "title": source_id,
            "body": body,
            "group_ids": groups or ["support"],
            "valid_from": valid_from,
            "valid_to": valid_to,
        },
        headers=csrf_headers(client),
    )
    assert created.status_code == 201, created.text
    article = created.json()
    published = client.post(
        f"/api/v1/articles/{article['id']}/publish",
        json={"version_id": article["versions"][0]["id"]},
        headers={**csrf_headers(client), "If-Match": str(article["revision"])},
    )
    assert published.status_code == 200, published.text
    return published.json()


def _drain_index_jobs():
    with SessionLocal() as db:
        while run_once(db):
            pass


def _import_and_get_ticket(client):
    client.post(
        "/api/v1/tickets/import",
        json={"tickets": [_ticket()]},
        headers=csrf_headers(client),
    )
    return client.get("/api/v1/tickets").json()["items"][0]["id"]


def test_publish_enqueues_index_and_builds_chunks():
    client, _ = _setup()
    article = _publish(
        client,
        "shipping-window",
        "# Shipping\n\nStandard dispatch takes two business days.\n\n"
        "Remote regions need one extra day.",
    )
    with SessionLocal() as db:
        job = db.scalar(select(JobOutbox).where(JobOutbox.kind == "article.index"))
        assert job is not None and job.status == "pending"
    assert run_once(SessionLocal()) is True
    fetched = client.get(f"/api/v1/articles/{article['id']}").json()
    version = fetched["versions"][0]
    assert version["index_status"] == "ready"
    assert version["chunk_count"] == 2  # heading merges into first paragraph
    with SessionLocal() as db:
        anchors = db.scalars(select(Chunk.anchor).order_by(Chunk.chunk_index)).all()
    assert anchors == [
        "shipping-window-v1-p1",
        "shipping-window-v1-p2",
    ]


def test_lexical_retrieval_filters_expired_and_restricted():
    client, _ = _setup()
    _publish(
        client,
        "shipping-window",
        "# Shipping\n\nStandard dispatch takes two business days from payment confirmation.",
    )
    _publish(
        client,
        "shipping-old",
        "# Old shipping\n\nDispatch took five business days under the old schedule.",
        valid_from="2019-01-01T00:00:00Z",
        valid_to="2020-01-01T00:00:00Z",
    )
    # Restricted-group articles are created by an owner (non-owners may
    # only work on articles for their own groups).
    owner = make_user(unique_email("own"), "ws-a", "owner")
    _publish(
        login_client(owner.email),
        "billing-dispatch",
        "# Billing\n\nDispatch billing adjustments take two business days.",
        groups=["billing"],
    )
    _drain_index_jobs()
    ticket_id = _import_and_get_ticket(client)
    run = client.post(
        f"/api/v1/tickets/{ticket_id}/retrieval",
        json={"mode": "lexical"},
        headers=csrf_headers(client),
    )
    assert run.status_code == 200, run.text
    sources = {e["source_id"] for e in run.json()["evidence"]}
    assert sources == {"shipping-window"}
    top_text = run.json()["evidence"][0]["text"]
    assert "two business days" in top_text


def test_vector_and_hybrid_paths_return_evidence():
    client, _ = _setup()
    _publish(
        client,
        "shipping-window",
        "# Shipping\n\nStandard dispatch takes two business days from payment confirmation.",
    )
    _drain_index_jobs()
    ticket_id = _import_and_get_ticket(client)
    for mode in ("vector", "hybrid"):
        run = client.post(
            f"/api/v1/tickets/{ticket_id}/retrieval",
            json={"mode": mode},
            headers=csrf_headers(client),
        )
        assert run.status_code == 200, run.text
        evidence = run.json()["evidence"]
        assert evidence, mode
        assert evidence[0]["source_id"] == "shipping-window"


def test_reindex_is_idempotent():
    client, _ = _setup()
    article = _publish(client, "shipping-window", "# Shipping\n\nDispatch takes two days.")
    _drain_index_jobs()
    with SessionLocal() as db:
        version_id = article["current_version_id"]
        from app.models import ArticleVersion

        version = db.get(ArticleVersion, version_id)
        build_index(db, version)
        build_index(db, version)
        db.commit()
        count = db.query(Chunk).filter(Chunk.article_version_id == version_id).count()
    assert count == 1  # heading merged into the single paragraph


def test_cross_workspace_retrieval_isolation_and_viewer_denied():
    client_a, _ = _setup()
    make_workspace("ws-b", "Workspace B")
    user_b = make_user(unique_email("b"), "ws-b", "operator", groups=["support"])
    client_b = login_client(user_b.email)
    _publish(
        client_b,
        "shipping-window",
        "# Shipping B\n\nDispatch in workspace B takes nine days.",
    )
    _publish(
        client_a,
        "shipping-window",
        "# Shipping A\n\nStandard dispatch takes two business days.",
    )
    _drain_index_jobs()
    ticket_a = _import_and_get_ticket(client_a)
    ticket_b = _import_and_get_ticket(client_b)

    run_b = client_b.post(
        f"/api/v1/tickets/{ticket_b}/retrieval",
        json={"mode": "lexical"},
        headers=csrf_headers(client_b),
    )
    assert run_b.status_code == 200
    assert client_a.get(f"/api/v1/retrieval-runs/{run_b.json()['id']}").status_code == 404

    run_a = client_a.post(
        f"/api/v1/tickets/{ticket_a}/retrieval",
        json={"mode": "lexical"},
        headers=csrf_headers(client_a),
    )
    texts = " ".join(e["text"] for e in run_a.json()["evidence"])
    assert "nine days" not in texts

    viewer = make_user(unique_email("v"), "ws-a", "viewer", groups=["support"])
    viewer_client = login_client(viewer.email)
    denied = viewer_client.post(
        f"/api/v1/tickets/{ticket_a}/retrieval",
        json={"mode": "lexical"},
        headers=csrf_headers(viewer_client),
    )
    assert denied.status_code == 403


def test_retrieval_run_read_requires_ticket_group():
    client, _ = _setup()
    _publish(
        client,
        "shipping-window",
        "# Shipping\n\nStandard dispatch takes two business days from payment confirmation.",
    )
    _drain_index_jobs()
    ticket_id = _import_and_get_ticket(client)
    run = client.post(
        f"/api/v1/tickets/{ticket_id}/retrieval",
        json={"mode": "lexical"},
        headers=csrf_headers(client),
    )
    assert run.status_code == 200, run.text
    outsider = make_user(unique_email("billing"), "ws-a", "operator", groups=["billing"])
    outsider_client = login_client(outsider.email)
    assert outsider_client.get(f"/api/v1/retrieval-runs/{run.json()['id']}").status_code == 404
    assert client.get(f"/api/v1/retrieval-runs/{run.json()['id']}").status_code == 200
