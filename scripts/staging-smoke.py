"""Operator staging smoke: real API + worker + provider calls.

Exercises login -> article -> publish/index -> ticket import -> hybrid
retrieval -> draft -> approve -> copy against a running stack.

Usage (from services/api, stack must be up):
    $env:MUSE_SMOKE_EMAIL = 'owner@staging.local'
    $env:MUSE_SMOKE_PASSWORD = '...'        # workspace owner password
    uv run python ../../scripts/staging-smoke.py

Prints statuses/counts/costs only — never secrets or customer text.
In fixture mode the draft is fixture-labelled; in sandbox mode this
makes real (metered) OpenAI calls for embeddings + one generation.
"""

import os
import time
import uuid

import httpx

BASE = os.environ.get("MUSE_SMOKE_BASE", "http://localhost:8000")
OWNER = os.environ.get("MUSE_SMOKE_EMAIL", "owner@staging.local")
PASSWORD = os.environ.get("MUSE_SMOKE_PASSWORD", "")

ARTICLE_BODY = (
    "# Shipping windows\n\n"
    "Orders placed before 14:00 UTC on a business day dispatch the same day. "
    "Orders placed after the cutoff dispatch the next business day.\n\n"
    "Standard delivery arrives within three to five business days after dispatch. "
    "Weekend and public-holiday orders are processed on the next business day."
)


def check(resp: httpx.Response, expected: int, label: str) -> dict:
    body = resp.json() if resp.content else {}
    print(f"{label}: HTTP {resp.status_code}")
    if resp.status_code != expected:
        raise SystemExit(f"FAILED {label}: expected {expected}, got {resp.status_code}: {body}")
    return body


def main() -> None:
    if not PASSWORD:
        raise SystemExit("set MUSE_SMOKE_PASSWORD to the workspace owner password")
    with httpx.Client(base_url=BASE, timeout=60) as client:
        login = client.post(
            "/api/v1/auth/login", json={"email": OWNER, "password": PASSWORD}
        )
        check(login, 200, "login owner")
        csrf = client.cookies.get("muse_csrf") or ""
        headers = {"X-CSRF-Token": csrf, "Content-Type": "application/json"}

        me = check(client.get("/api/v1/auth/me"), 200, "me")
        print("active workspace:", me.get("active_workspace_id"))

        created = check(
            client.post(
                "/api/v1/articles",
                json={
                    "source_id": "staging-smoke-shipping",
                    "title": "Staging smoke shipping windows",
                    "locale": "en",
                    "body": ARTICLE_BODY,
                    "group_ids": ["support"],
                },
                headers=headers,
            ),
            201,
            "create article",
        )
        article_id = created["id"]
        version_id = created["versions"][0]["id"]
        published = check(
            client.post(
                f"/api/v1/articles/{article_id}/publish",
                json={"version_id": version_id},
                headers={**headers, "If-Match": str(created["revision"])},
            ),
            200,
            "publish article",
        )
        print("article status:", published["status"])

        deadline = time.time() + 180
        index_status = "unknown"
        while time.time() < deadline:
            detail = check(client.get(f"/api/v1/articles/{article_id}"), 200, "get article")
            index_status = detail["versions"][0]["index_status"]
            if index_status in ("ready", "failed"):
                break
            time.sleep(3)
        print("index_status:", index_status, "chunks:", detail["versions"][0]["chunk_count"])
        if index_status != "ready":
            raise SystemExit("FAILED: article indexing did not reach ready")

        imported = check(
            client.post(
                "/api/v1/tickets/import",
                json={
                    "tickets": [
                        {
                            "external_id": "staging-smoke-ticket-1",
                            "revision": 1,
                            "subject": "When will my order ship?",
                            "body_redacted": (
                                "Hello, I placed my order this morning before the "
                                "cutoff. When will it dispatch and when will it arrive?"
                            ),
                            "locale": "en",
                            "group_ids": ["support"],
                            "topic": "shipping",
                            "urgency": "normal",
                        }
                    ]
                },
                headers=headers,
            ),
            200,
            "import ticket",
        )
        print("import result:", imported)

        listing = check(client.get("/api/v1/tickets?topic=shipping"), 200, "list tickets")
        ticket = next(
            t for t in listing["items"] if t["external_id"] == "staging-smoke-ticket-1"
        )
        print("ticket review_status:", ticket["review_status"])

        run = check(
            client.post(
                f"/api/v1/tickets/{ticket['id']}/retrieval",
                json={"mode": "hybrid"},
                headers=headers,
            ),
            200,
            "retrieval hybrid",
        )
        print(
            "evidence:", len(run["evidence"]),
            "sources:", sorted({e["source_id"] for e in run["evidence"]}),
            "conflicting:", run["conflicting"],
        )

        # DraftIn accepts mode/top_k only; a retrieval_run_id field was
        # silently ignored. Draft generation runs its own retrieval, so
        # request the same hybrid mode as the retrieval step above.
        started = check(
            client.post(
                f"/api/v1/tickets/{ticket['id']}/drafts",
                json={"mode": "hybrid"},
                headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
            ),
            202,
            "start draft",
        )
        draft_id = started["draft_id"]
        deadline = time.time() + 240
        draft = {}
        while time.time() < deadline:
            draft = check(client.get(f"/api/v1/drafts/{draft_id}"), 200, "poll draft")
            if draft["status"] not in ("pending", "running", "queued", "generating"):
                break
            time.sleep(3)
        print(
            "draft status:", draft.get("status"),
            "| model:", draft.get("model"),
            "| provider:", draft.get("provider"),
            "| cost_usd:", draft.get("cost_usd"),
            "| reply chars:", len(draft.get("reply") or draft.get("text") or ""),
            "| claims:", len(draft.get("claims") or []),
            "| fixture_label:", draft.get("fixture_label"),
            "| reason_code:", draft.get("reason_code"),
        )
        if not (draft.get("reply") or draft.get("text")):
            raise SystemExit(f"FAILED: draft produced no reply: {draft.get('reason')}")

        decision = check(
            client.post(
                f"/api/v1/drafts/{draft_id}/decisions",
                json={"action": "approve"},
                headers={**headers, "If-Match": str(draft["revision"])},
            ),
            200,
            "approve draft",
        )
        print("decision:", decision.get("decision") or decision.get("action"))

        copied = check(
            client.get(f"/api/v1/drafts/{draft_id}/copy"), 200, "copy approved draft"
        )
        print("copied text chars:", len(copied.get("text") or ""))

        usage = check(client.get("/api/v1/usage"), 200, "usage")
        print("usage cost_usd:", usage.get("cost_usd"), "requests:", usage.get("requests"))

    print("STAGING SMOKE OK")


if __name__ == "__main__":
    main()
