"""Phase 1: idempotent import, ticket versions, group grants, articles."""

from __future__ import annotations

from tests.conftest import (
    csrf_headers,
    login_client,
    make_user,
    make_workspace,
    unique_email,
)


def _ticket(
    external_id: str,
    revision: int = 1,
    body: str = "How long is dispatch?",
    topic: str = "shipping",
):
    return {
        "external_id": external_id,
        "revision": revision,
        "subject": "Dispatch question",
        "body_redacted": body,
        "locale": "en",
        "group_ids": ["support"],
        "topic": topic,
        "urgency": "normal",
        "requester_ref": "req-1",
    }


def _operator(groups=None):
    make_workspace("ws-a", "Workspace A")
    user = make_user(unique_email("op"), "ws-a", "operator", groups=groups or ["support"])
    return login_client(user.email), user


def test_import_idempotent_revisions_and_conflicts():
    client, _ = _operator()
    payload = {"tickets": [_ticket("ext-1"), _ticket("ext-2", topic="returns")]}
    first = client.post("/api/v1/tickets/import", json=payload, headers=csrf_headers(client))
    assert first.status_code == 200
    assert first.json() == {"imported": 2, "skipped": 0, "conflicts": []}

    replay = client.post("/api/v1/tickets/import", json=payload, headers=csrf_headers(client))
    assert replay.json() == {"imported": 0, "skipped": 2, "conflicts": []}

    newer = client.post(
        "/api/v1/tickets/import",
        json={"tickets": [_ticket("ext-1", revision=2, body="Updated body text")]},
        headers=csrf_headers(client),
    )
    assert newer.json()["imported"] == 1

    listing = client.get("/api/v1/tickets?topic=shipping")
    assert listing.status_code == 200
    ticket_id = listing.json()["items"][0]["id"]
    detail = client.get(f"/api/v1/tickets/{ticket_id}")
    assert detail.json()["revision"] == 2
    assert detail.json()["body"] == "Updated body text"
    assert len(detail.json()["versions"]) == 2
    assert "requester_ref" not in detail.text

    conflict = client.post(
        "/api/v1/tickets/import",
        json={"tickets": [_ticket("ext-1", revision=2, body="Different body")]},
        headers=csrf_headers(client),
    )
    assert conflict.json()["conflicts"] == ["ext-1"]


def test_unauthorized_group_and_viewer_summary_only():
    make_workspace("ws-a", "Workspace A")
    support_user = make_user(unique_email("sup"), "ws-a", "operator", groups=["support"])
    importer = login_client(support_user.email)
    importer.post(
        "/api/v1/tickets/import",
        json={"tickets": [_ticket("ext-9")]},
        headers=csrf_headers(importer),
    )
    ticket_id = importer.get("/api/v1/tickets").json()["items"][0]["id"]

    outsider = make_user(unique_email("out"), "ws-a", "operator", groups=["billing"])
    outsider_client = login_client(outsider.email)
    assert outsider_client.get("/api/v1/tickets").json()["items"] == []
    assert outsider_client.get(f"/api/v1/tickets/{ticket_id}").status_code == 404

    viewer = make_user(unique_email("view"), "ws-a", "viewer", groups=["support"])
    viewer_client = login_client(viewer.email)
    summary = viewer_client.get(f"/api/v1/tickets/{ticket_id}")
    assert summary.status_code == 200
    assert summary.json()["body"] is None
    assert summary.json()["preview"]

    denied = viewer_client.post(
        "/api/v1/tickets/import",
        json={"tickets": [_ticket("ext-10")]},
        headers=csrf_headers(viewer_client),
    )
    assert denied.status_code == 403


def test_import_rejects_foreign_group_for_non_owner():
    client, _ = _operator(groups=["billing"])
    resp = client.post(
        "/api/v1/tickets/import",
        json={"tickets": [_ticket("ext-foreign")]},
        headers=csrf_headers(client),
    )
    assert resp.status_code == 403


def test_article_lifecycle_with_if_match():
    client, _ = _operator()
    created = client.post(
        "/api/v1/articles",
        json={
            "source_id": "shipping-window",
            "title": "Shipping windows",
            "locale": "en",
            "body": "# Shipping\n\nStandard dispatch takes two business days.",
            "group_ids": ["support"],
        },
        headers=csrf_headers(client),
    )
    assert created.status_code == 201
    article = created.json()
    assert article["status"] == "draft"
    version_id = article["versions"][0]["id"]

    missing = client.post(
        f"/api/v1/articles/{article['id']}/publish",
        json={"version_id": version_id},
        headers=csrf_headers(client),
    )
    assert missing.status_code == 428

    stale = client.post(
        f"/api/v1/articles/{article['id']}/publish",
        json={"version_id": version_id},
        headers={**csrf_headers(client), "If-Match": "999"},
    )
    assert stale.status_code == 412

    published = client.post(
        f"/api/v1/articles/{article['id']}/publish",
        json={"version_id": version_id},
        headers={**csrf_headers(client), "If-Match": str(article["revision"])},
    )
    assert published.status_code == 200
    assert published.json()["status"] == "published"
    assert published.json()["current_version_id"] == version_id


def test_cross_workspace_records_are_invisible():
    make_workspace("ws-a", "Workspace A")
    make_workspace("ws-b", "Workspace B")
    user_a = make_user(unique_email("a"), "ws-a", "operator", groups=["support"])
    user_b = make_user(unique_email("b"), "ws-b", "operator", groups=["support"])
    client_a = login_client(user_a.email)
    client_b = login_client(user_b.email)
    client_a.post(
        "/api/v1/tickets/import",
        json={"tickets": [_ticket("ext-a")]},
        headers=csrf_headers(client_a),
    )
    ticket_id = client_a.get("/api/v1/tickets").json()["items"][0]["id"]
    article = client_a.post(
        "/api/v1/articles",
        json={"source_id": "s1", "title": "T", "body": "Body text", "group_ids": ["support"]},
        headers=csrf_headers(client_a),
    ).json()

    assert client_b.get(f"/api/v1/tickets/{ticket_id}").status_code == 404
    assert client_b.get(f"/api/v1/articles/{article['id']}").status_code == 404
    assert client_b.get("/api/v1/tickets").json()["items"] == []


def test_inbox_filters_search_and_last_sync():
    client, _ = _operator()
    client.post(
        "/api/v1/tickets/import",
        json={
            "tickets": [
                _ticket("f-1", topic="shipping", body="Dispatch timing question"),
                _ticket("f-2", topic="returns", body="Return postage question"),
            ]
        },
        headers=csrf_headers(client),
    )
    shipping = client.get("/api/v1/tickets?topic=shipping").json()
    assert [i["external_id"] for i in shipping["items"]] == ["f-1"]
    assert shipping["last_sync_at"]
    searched = client.get("/api/v1/tickets?q=postage").json()
    assert [i["external_id"] for i in searched["items"]] == ["f-2"]


def test_article_group_grants_on_create_publish_retire_and_serialize():
    client, _ = _operator(groups=["support"])
    owner = make_user(unique_email("own"), "ws-a", "owner")
    owner_client = login_client(owner.email)

    # Non-owner cannot create an article for a group they do not hold.
    foreign = client.post(
        "/api/v1/articles",
        json={
            "source_id": "billing-policy",
            "title": "Billing",
            "body": "# Billing\n\nBilling adjustments take three days.",
            "group_ids": ["billing"],
        },
        headers=csrf_headers(client),
    )
    assert foreign.status_code == 403

    # Owner creates + publishes the billing article; support operator
    # cannot see it, publish over it, or retire it.
    created = owner_client.post(
        "/api/v1/articles",
        json={
            "source_id": "billing-policy",
            "title": "Billing",
            "body": "# Billing\n\nBilling adjustments take three days.",
            "group_ids": ["billing"],
        },
        headers=csrf_headers(owner_client),
    )
    assert created.status_code == 201, created.text
    article = created.json()
    assert client.get(f"/api/v1/articles/{article['id']}").status_code == 404
    published = owner_client.post(
        f"/api/v1/articles/{article['id']}/publish",
        json={"version_id": article["versions"][0]["id"]},
        headers={**csrf_headers(owner_client), "If-Match": str(article["revision"])},
    )
    assert published.status_code == 200, published.text
    retire = client.post(
        f"/api/v1/articles/{article['id']}/retire",
        json={},
        headers={**csrf_headers(client), "If-Match": str(published.json()["revision"])},
    )
    assert retire.status_code == 403

    # A billing draft version on a support-published article must not leak
    # into the support operator's serialised view.
    support_article = client.post(
        "/api/v1/articles",
        json={
            "source_id": "shipping-window",
            "title": "Shipping",
            "body": "# Shipping\n\nStandard dispatch takes two business days.",
            "group_ids": ["support"],
        },
        headers=csrf_headers(client),
    ).json()
    client.post(
        f"/api/v1/articles/{support_article['id']}/publish",
        json={"version_id": support_article["versions"][0]["id"]},
        headers={**csrf_headers(client), "If-Match": str(support_article["revision"])},
    )
    owner_client.post(
        "/api/v1/articles",
        json={
            "source_id": "shipping-window",
            "title": "Shipping",
            "body": "# Shipping\n\nSecret billing-only wording.",
            "group_ids": ["billing"],
        },
        headers=csrf_headers(owner_client),
    )
    view = client.get(f"/api/v1/articles/{support_article['id']}")
    assert view.status_code == 200, view.text
    assert len(view.json()["versions"]) == 1
    assert "Secret billing-only" not in view.text


def test_retire_requires_if_match():
    client, _ = _operator()
    created = client.post(
        "/api/v1/articles",
        json={
            "source_id": "retire-guard",
            "title": "Retire guard",
            "body": "# Policy\n\nStandard dispatch takes two business days.",
            "group_ids": ["support"],
        },
        headers=csrf_headers(client),
    ).json()
    client.post(
        f"/api/v1/articles/{created['id']}/publish",
        json={"version_id": created["versions"][0]["id"]},
        headers={**csrf_headers(client), "If-Match": str(created["revision"])},
    )
    bare = client.post(
        f"/api/v1/articles/{created['id']}/retire",
        json={},
        headers=csrf_headers(client),
    )
    assert bare.status_code == 428
    assert bare.json()["code"] == "if_match_required"


def test_article_inverted_validity_window_rejected():
    client, _ = _operator()
    resp = client.post(
        "/api/v1/articles",
        json={
            "source_id": "bad-window",
            "title": "Bad window",
            "body": "# Policy\n\nSome policy text.",
            "group_ids": ["support"],
            "valid_from": "2030-01-01T00:00:00Z",
            "valid_to": "2020-01-01T00:00:00Z",
        },
        headers=csrf_headers(client),
    )
    assert resp.status_code == 422


def test_import_older_revision_does_not_roll_back_current():
    client, _ = _operator()
    client.post(
        "/api/v1/tickets/import",
        json={"tickets": [_ticket("ext-gap", revision=1, body="First body")]},
        headers=csrf_headers(client),
    )
    client.post(
        "/api/v1/tickets/import",
        json={"tickets": [_ticket("ext-gap", revision=3, body="Third body")]},
        headers=csrf_headers(client),
    )
    late = client.post(
        "/api/v1/tickets/import",
        json={"tickets": [_ticket("ext-gap", revision=2, body="Second body")]},
        headers=csrf_headers(client),
    )
    assert late.json()["imported"] == 1
    detail = client.get("/api/v1/tickets").json()["items"][0]
    ticket_id = detail["id"]
    fetched = client.get(f"/api/v1/tickets/{ticket_id}").json()
    assert fetched["revision"] == 3
    assert fetched["body"] == "Third body"
    assert len(fetched["versions"]) == 3


def test_import_redacts_identifiers_at_rest():
    client, _ = _operator()
    payload = {
        "tickets": [
            _ticket(
                "ext-pii",
                body="Contact jane@example.com about dispatch for order 1234567890123.",
            )
        ]
    }
    first = client.post("/api/v1/tickets/import", json=payload, headers=csrf_headers(client))
    assert first.json() == {"imported": 1, "skipped": 0, "conflicts": []}
    replay = client.post("/api/v1/tickets/import", json=payload, headers=csrf_headers(client))
    assert replay.json()["skipped"] == 1
    ticket_id = client.get("/api/v1/tickets").json()["items"][0]["id"]
    detail = client.get(f"/api/v1/tickets/{ticket_id}").json()
    assert "jane@example.com" not in (detail["body"] or "")
    assert "[REDACTED_EMAIL]" in (detail["body"] or "")


def test_sanitize_strips_unquoted_event_handlers():
    from app.muse.articles import sanitize_body

    cleaned = sanitize_body('<p onclick=steal()>Hi</p><img src=x onerror="boom()">')
    assert "onclick" not in cleaned
    assert "onerror" not in cleaned
    assert "Hi" in cleaned
