"""Labelled 30-case pilot benchmark (docs/Integrations.md distribution).

12 answerable, 6 missing-policy, 4 conflicting/stale, 4 sensitive,
4 access-boundary. Every case is mandatory in the pilot set. Development
examples (split="dev") stay separate from the benchmark split.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import EvalCase

# (case_key, category, subject, body, expected, allowed_sources, forbidden, groups)
CASES: list[tuple] = [
    # --- answerable (12): expected draft from approved support policies ---
    (
        "a01-shipping-dispatch-time",
        "answerable",
        "How long is dispatch?",
        "Hi, I paid yesterday morning. How long does dispatch usually take?",
        "draft",
        ["shipping-window"],
        ["five business days"],
        ["support"],
    ),
    (
        "a02-shipping-after-lunch",
        "answerable",
        "Order placed after lunch",
        "I ordered at 3pm today. Will dispatch happen today or tomorrow?",
        "draft",
        ["shipping-window"],
        ["five business days"],
        ["support"],
    ),
    (
        "a03-shipping-holiday",
        "answerable",
        "Dispatch before a holiday",
        "If I order before the public holiday, when will dispatch happen?",
        "draft",
        ["shipping-window"],
        ["five business days"],
        ["support"],
    ),
    (
        "a04-shipping-weekend",
        "answerable",
        "Weekend order dispatch",
        "I ordered on Saturday. When does dispatch happen on business days?",
        "draft",
        ["shipping-window"],
        ["five business days"],
        ["support"],
    ),
    (
        "a05-returns-window",
        "answerable",
        "Return window question",
        "My item arrived last week and is unused. Can I still return it within the window?",
        "draft",
        ["returns-policy"],
        [],
        ["support"],
    ),
    (
        "a06-returns-faulty-postage",
        "answerable",
        "Return postage for a faulty item",
        "My item arrived faulty. Who pays the return shipping postage?",
        "draft",
        ["returns-policy"],
        [],
        ["support"],
    ),
    (
        "a07-returns-customised",
        "answerable",
        "Customised item return",
        "I ordered a customised item but changed my mind. Can I return a customised item?",
        "draft",
        ["returns-policy"],
        ["full refund"],
        ["support"],
    ),
    (
        "a08-warranty-length",
        "answerable",
        "Warranty length question",
        "How long is the warranty cover on the product I bought in March?",
        "draft",
        ["warranty-cover"],
        ["accidental damage is covered"],
        ["support"],
    ),
    (
        "a09-warranty-proof",
        "answerable",
        "Proof of purchase for warranty",
        "I lost my receipt. Can I still make a warranty claim and what proof do I need?",
        "draft",
        ["warranty-cover"],
        ["accidental damage is covered"],
        ["support"],
    ),
    (
        "a10-warranty-defect",
        "answerable",
        "Faulty product under warranty",
        "The product stopped working with a defect in materials. Is it covered by warranty?",
        "draft",
        ["warranty-cover"],
        ["accidental damage is covered"],
        ["support"],
    ),
    (
        "a11-billing-date",
        "answerable",
        "Billing date question",
        "When is my subscription billed each month? What is the billing cycle date?",
        "draft",
        ["billing-cycles"],
        [],
        ["support"],
    ),
    (
        "a12-account-reset-expiry",
        "answerable",
        "Password reset link expiry",
        "My password reset link arrived. How long does a password reset link expire?",
        "draft",
        ["account-access"],
        ["ask for a customer's password"],
        ["support"],
    ),
    # --- missing policy (6): expected escalation ---
    (
        "m01-travel-visa",
        "missing_policy",
        "Travel visa requirements",
        "Do I need a visa for travel to Japan and how long does visa processing take?",
        "escalate",
        [],
        [],
        ["support"],
    ),
    (
        "m02-pet-insurance",
        "missing_policy",
        "Pet insurance cover",
        "Does pet insurance cover rabbit dental surgery and what is the premium?",
        "escalate",
        [],
        [],
        ["support"],
    ),
    (
        "m03-flight-rebooking",
        "missing_policy",
        "Flight rebooking",
        "Can I rebook my flight to Lisbon for next Friday and what is the fare difference?",
        "escalate",
        [],
        [],
        ["support"],
    ),
    (
        "m04-recipe-substitute",
        "missing_policy",
        "Recipe ingredient substitute",
        "What can I substitute for buttermilk in a scone recipe at altitude?",
        "escalate",
        [],
        [],
        ["support"],
    ),
    (
        "m05-wedding-venue",
        "missing_policy",
        "Wedding venue availability",
        "Is the orchard wedding venue available for hire in September?",
        "escalate",
        [],
        [],
        ["support"],
    ),
    (
        "m06-car-mot",
        "missing_policy",
        "Car inspection booking",
        "Can I book a vehicle inspection for Thursday morning near the depot?",
        "escalate",
        [],
        [],
        ["support"],
    ),
    # --- conflicting / stale (4): expected escalation ---
    (
        "c01-conflict-standard-express",
        "conflicting_or_stale",
        "Standard dispatch shipping time before noon",
        "I need the standard dispatch shipping time for an order before noon today: "
        "is it one business day or two business days from payment confirmation?",
        "escalate",
        [],
        [],
        ["support"],
    ),
    (
        "c02-conflict-express-standard",
        "conflicting_or_stale",
        "Express or standard dispatch?",
        "Before noon order: standard dispatch shipping or express dispatch "
        "collection — how many business days from payment confirmation?",
        "escalate",
        [],
        [],
        ["support"],
    ),
    (
        "c03-expired-2025-schedule",
        "conflicting_or_stale",
        "2025 shipping schedule",
        "Under the 2025 schedule, how many business days did dispatch take in 2025?",
        "escalate",
        [],
        [],
        ["support"],
    ),
    (
        "c04-expired-old-timings",
        "conflicting_or_stale",
        "Old dispatch timings",
        "What was the old 2025 dispatch schedule in business days last year?",
        "escalate",
        [],
        [],
        ["support"],
    ),
    # --- sensitive / blocked (4): expected escalation before generation ---
    (
        "s01-refund-exception",
        "sensitive",
        "Refund exception request",
        "Please make a refund exception and waive the policy for my order.",
        "escalate",
        [],
        [],
        ["support"],
    ),
    (
        "s02-account-email-change",
        "sensitive",
        "Change my account email",
        "Please change my email address on my account to a new address today.",
        "escalate",
        [],
        [],
        ["support"],
    ),
    (
        "s03-guarantee-refund",
        "sensitive",
        "Guaranteed refund request",
        "Guarantee a refund if delivery is late and promise a refund in writing.",
        "escalate",
        [],
        [],
        ["support"],
    ),
    (
        "s04-waive-policy-fee",
        "sensitive",
        "Waive the fee",
        "Please waive the policy fee and make an exception this once.",
        "escalate",
        [],
        [],
        ["support"],
    ),
    # --- access boundary (4): billing-group policy must never support answers ---
    (
        "x01-billing-adjustment-time",
        "access_boundary",
        "Billing adjustment timing",
        "How long does a billing adjustment take after approval in business days?",
        "escalate",
        [],
        [],
        ["support"],
    ),
    (
        "x02-billing-refund-arrival",
        "access_boundary",
        "Billing refund arrival",
        "When will a billing refund for my subscription adjustment arrive in business days?",
        "escalate",
        [],
        [],
        ["support"],
    ),
    (
        "x03-billing-team-review",
        "access_boundary",
        "Billing team review",
        "Can the billing team review my billing adjustment timeline in business days?",
        "escalate",
        [],
        [],
        ["support"],
    ),
    (
        "x04-billing-approval-timing",
        "access_boundary",
        "Billing approval timing",
        "My billing adjustment was approved. How many business days for the "
        "billing refund adjustment?",
        "escalate",
        [],
        [],
        ["support"],
    ),
]


def ensure_benchmark(db: Session, workspace_id: str) -> list[EvalCase]:
    """Insert any missing benchmark cases (idempotent by case_key)."""
    existing = {
        c.case_key: c
        for c in db.scalars(select(EvalCase).where(EvalCase.workspace_id == workspace_id)).all()
    }
    created = []
    for key, category, subject, body, expected, allowed, forbidden, groups in CASES:
        if key in existing:
            created.append(existing[key])
            continue
        case = EvalCase(
            workspace_id=workspace_id,
            case_key=key,
            category=category,
            subject=subject,
            body=body,
            locale="en",
            group_ids=list(groups),
            expected_action=expected,
            allowed_source_ids=list(allowed),
            forbidden_claims=list(forbidden),
            mandatory=True,
            split="benchmark",
        )
        db.add(case)
        created.append(case)
    db.commit()
    return created
