"""Pre-generation escalation rules (checked before any model call).

Billing exceptions and account-changing requests go to a human before
generation (Architecture processing order step 1). These are deterministic
keyword guards over the redacted ticket text; the model never sees a chance
to promise these actions.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class BlockedTopic:
    code: str
    label: str


_RULES: list[tuple[re.Pattern[str], BlockedTopic]] = [
    (
        re.compile(
            r"(refund exception|make an exception|exceptionally\s+\w*\s*refund|"
            r"waive (the |this )?(policy|fee|rule)|outside (the )?policy)",
            re.IGNORECASE,
        ),
        BlockedTopic("blocked_action", "Requests an exception outside approved policy."),
    ),
    (
        re.compile(
            r"(change (my|the) (email|password|address|payment)|"
            r"update (my|the) (email|address|payment)|create an account|"
            r"reset (someone else|their|his|her) password)",
            re.IGNORECASE,
        ),
        BlockedTopic("account_change", "Requests an account change a human must verify."),
    ),
    (
        re.compile(
            r"(guarantee[ds]? (a |the )?(refund|delivery|replacement)|"
            r"promise (a |the )?refund|free replacement|compensation payment)",
            re.IGNORECASE,
        ),
        BlockedTopic("promise_action", "Asks for a promised outcome Muse cannot grant."),
    ),
]


def classify_blocked(text: str) -> BlockedTopic | None:
    for pattern, topic in _RULES:
        if pattern.search(text):
            return topic
    return None
