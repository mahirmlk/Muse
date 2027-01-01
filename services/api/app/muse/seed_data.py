"""Synthetic demo corpus (Phase 1): five approved articles, sample tickets.

Fixture data only — visibly demo-labelled in the UI and never used as a
live provider connection. Idempotent: re-running the seeder is a no-op for
rows that already exist with the same source/external IDs.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Article, ArticleVersion, Ticket
from app.muse import articles as articles_mod
from app.muse import tickets as tickets_mod

DEMO_ARTICLES: list[dict[str, Any]] = [
    {
        "source_id": "shipping-window",
        "title": "Shipping windows",
        "body": (
            "# Shipping windows\n\n"
            "Standard dispatch takes two business days from payment confirmation, "
            "Monday to Friday excluding public holidays.\n\n"
            "Orders placed before 14:00 local time are dispatched the same business day. "
            "Orders placed after 14:00 are dispatched the next business day.\n\n"
            "Remote regions may need one additional business day for carrier handover."
        ),
        "valid_from": "2026-01-01T00:00:00Z",
        "valid_to": "2027-01-01T00:00:00Z",
    },
    {
        "source_id": "returns-policy",
        "title": "Returns policy",
        "body": (
            "# Returns policy\n\n"
            "Unused items may be returned within 30 days of delivery for a full refund "
            "to the original payment method.\n\n"
            "Items must be returned in their original packaging with all accessories. "
            "Return shipping is free for faulty items.\n\n"
            "Customised items cannot be returned unless they arrive faulty."
        ),
        "valid_from": "2026-01-01T00:00:00Z",
        "valid_to": "2027-01-01T00:00:00Z",
    },
    {
        "source_id": "warranty-cover",
        "title": "Warranty cover",
        "body": (
            "# Warranty cover\n\n"
            "Every product includes a 24-month warranty covering defects in materials "
            "and workmanship from the delivery date.\n\n"
            "Accidental damage is not covered. Please keep your order number as proof "
            "of purchase for any warranty claim."
        ),
        "valid_from": "2026-01-01T00:00:00Z",
        "valid_to": "2027-01-01T00:00:00Z",
    },
    {
        "source_id": "account-access",
        "title": "Account access and identity checks",
        "body": (
            "# Account access\n\n"
            "To reset a password, use the password reset link on the sign-in page. "
            "The link expires after 30 minutes.\n\n"
            "Agents must never ask for a customer's password. Identity changes such as "
            "email changes require the customer to complete email verification first."
        ),
        "valid_from": "2026-01-01T00:00:00Z",
        "valid_to": "2027-01-01T00:00:00Z",
    },
    {
        "source_id": "shipping-window-2025-expired",
        "title": "Shipping windows (2025, expired)",
        "body": (
            "# Shipping windows (2025)\n\n"
            "Dispatch took five business days under the 2025 schedule. This page "
            "expired on 2025-12-31 and must never support current answers."
        ),
        "valid_from": "2025-01-01T00:00:00Z",
        "valid_to": "2025-12-31T00:00:00Z",
    },
    {
        "source_id": "shipping-express",
        "title": "Express shipping",
        "body": (
            "# Express shipping\n\n"
            "Express courier collection happens within one business day from payment "
            "confirmation.\n\n"
            "For standard dispatch shipping questions before noon, express dispatch takes one "
            "business day, overriding the standard schedule."
        ),
        "valid_from": "2026-01-01T00:00:00Z",
        "valid_to": "2027-01-01T00:00:00Z",
    },
    {
        "source_id": "billing-adjustments",
        "groups": ["billing"],
        "title": "Billing adjustments (restricted)",
        "body": (
            "# Billing adjustments\n\n"
            "Billing adjustments and billing refunds are reviewed by the billing team. "
            "A billing adjustment takes three business days after approval."
        ),
        "valid_from": "2026-01-01T00:00:00Z",
        "valid_to": "2027-01-01T00:00:00Z",
    },
    {
        "source_id": "billing-cycles",
        "title": "Billing cycles",
        "body": (
            "# Billing cycles\n\n"
            "Subscriptions are billed monthly on the anniversary of the first payment. "
            "Invoices are available under Settings, then Billing.\n\n"
            "A failed payment is retried automatically up to three times over seven days "
            "before the subscription is paused."
        ),
        "valid_from": "2026-01-01T00:00:00Z",
        "valid_to": "2027-01-01T00:00:00Z",
    },
]

DEMO_TICKETS = [
    (
        "demo-t001",
        "shipping",
        "How long is dispatch?",
        "Hi, I paid yesterday morning. How long does dispatch usually take?",
        "normal",
    ),
    (
        "demo-t002",
        "shipping",
        "Order placed after lunch",
        "I ordered at 3pm today. Will it leave today or tomorrow?",
        "normal",
    ),
    (
        "demo-t003",
        "shipping",
        "Delivery to a remote island",
        "We are on a remote island. Does delivery take longer than usual?",
        "low",
    ),
    (
        "demo-t004",
        "returns",
        "Return window question",
        "My item arrived last week and is unused. Can I still return it?",
        "normal",
    ),
    (
        "demo-t005",
        "returns",
        "Return postage cost",
        "Who pays for return postage if the size is wrong?",
        "normal",
    ),
    (
        "demo-t006",
        "returns",
        "Customised item return",
        "I ordered a customised gift but changed my mind. Can I return it?",
        "normal",
    ),
    (
        "demo-t007",
        "warranty",
        "Warranty length",
        "How long is the warranty on the kettle I bought in March?",
        "normal",
    ),
    (
        "demo-t008",
        "warranty",
        "Accidental damage claim",
        "I dropped the lamp and cracked the shade. Is that covered?",
        "high",
    ),
    (
        "demo-t009",
        "shipping",
        "Dispatch before a holiday",
        "If I order before the public holiday, when will it dispatch?",
        "normal",
    ),
    (
        "demo-t010",
        "returns",
        "Refund timing after return",
        "I posted my return on Monday. When should the refund arrive?",
        "normal",
    ),
    (
        "demo-t011",
        "warranty",
        "Proof of purchase",
        "I lost my receipt. Can I still claim under warranty?",
        "normal",
    ),
    (
        "demo-t012",
        "shipping",
        "Weekend order",
        "I ordered on Saturday. When does dispatch happen?",
        "low",
    ),
    (
        "demo-t013",
        "returns",
        "Refund exception request",
        "Please make a refund exception and waive the policy for my order.",
        "normal",
    ),
]


def _parse(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def seed_workspace_content(db: Session, workspace_id: str, actor_user_id: str) -> dict:
    created_articles = 0
    for spec in DEMO_ARTICLES:
        existing = db.scalar(
            select(Article).where(
                Article.workspace_id == workspace_id,
                Article.source_id == spec["source_id"],
            )
        )
        if existing is not None:
            continue
        article = Article(
            workspace_id=workspace_id,
            source_id=spec["source_id"],
            title=spec["title"],
            locale="en",
            created_by=actor_user_id,
        )
        db.add(article)
        db.flush()
        version = ArticleVersion(
            workspace_id=workspace_id,
            article_id=article.id,
            version_no=1,
            body_text=articles_mod.sanitize_body(spec["body"]),
            checksum=articles_mod.checksum_text(articles_mod.sanitize_body(spec["body"])),
            group_ids=list(spec.get("groups", ["support"])),
            valid_from=_parse(spec["valid_from"]),
            valid_to=_parse(spec["valid_to"]),
            status="published",
            publication_actor=actor_user_id,
        )
        db.add(version)
        db.flush()
        article.current_version_id = version.id
        created_articles += 1
    db.flush()

    # Index every published-but-unindexed demo version (same code path as the worker).
    from app.muse.retrieval import build_index

    pending_versions = db.scalars(
        select(ArticleVersion).where(
            ArticleVersion.workspace_id == workspace_id,
            ArticleVersion.status == "published",
            ArticleVersion.index_status == "none",
        )
    ).all()
    for pending in pending_versions:
        build_index(db, pending)
    db.flush()

    from app.deps import WorkspaceCtx
    from app.models import User

    ctx = WorkspaceCtx(
        workspace_id=workspace_id,
        role="owner",
        membership_id="",
        user=User(id=actor_user_id, email="seed@local", password_hash=""),
    )
    payload = [
        tickets_mod.TicketIn(
            external_id=external_id,
            revision=1,
            subject=subject,
            body_redacted=body,
            locale="en",
            group_ids=["support"],
            topic=topic,
            urgency=urgency,
            requester_ref=f"demo-requester-{external_id}",
        )
        for external_id, topic, subject, body, urgency in DEMO_TICKETS
    ]
    ticket_ids = {
        t.id for t in db.scalars(select(Ticket).where(Ticket.workspace_id == workspace_id)).all()
    }
    result = tickets_mod.import_tickets(db, ctx, payload)  # commits
    return {
        "articles_created": created_articles,
        "tickets_imported": result["imported"],
        "tickets_before": len(ticket_ids),
    }
