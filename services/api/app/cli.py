"""Local CLI. Seed/demo commands run only in local fixture mode.

Usage (from services/api):
    uv run python -m app.cli seed-demo
    uv run python -m app.cli create-user EMAIL PASSWORD WORKSPACE_SLUG ROLE [GROUPS_CSV]
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.config import get_settings
from app.db import SessionLocal, bind_context, init_db
from app.models import MagicLink, Membership, User, Workspace
from app.security import hash_password, new_token, token_hash

DEMO_PASSWORD = "DemoPass!123"  # local fixture accounts only; never production

WORKSPACES = [
    ("northwind-demo", "Northwind Support (Demo)"),
    ("contoso-demo", "Contoso Support (Demo)"),
]

USERS = [
    ("owner@northwind.demo", "Northwind Owner", "northwind-demo", "owner", []),
    ("agent@northwind.demo", "Northwind Agent", "northwind-demo", "operator", ["support"]),
    ("viewer@northwind.demo", "Northwind Viewer", "northwind-demo", "viewer", ["support"]),
    ("owner@contoso.demo", "Contoso Owner", "contoso-demo", "owner", []),
]


def _guard_local_fixture(command: str) -> None:
    settings = get_settings()
    if not (settings.is_local_like and settings.integration_mode == "fixture"):
        print(
            f"error: `{command}` is local-fixture only "
            f"(APP_ENV={settings.app_env}, INTEGRATION_MODE={settings.integration_mode}).",
            file=sys.stderr,
        )
        raise SystemExit(2)


def _ensure_workspace(db, slug: str, name: str) -> Workspace:
    ws = db.scalar(select(Workspace).where(Workspace.slug == slug))
    if ws is None:
        ws = Workspace(slug=slug, name=name)
        db.add(ws)
        db.flush()
    return ws


def seed_demo() -> int:
    _guard_local_fixture("seed-demo")
    init_db()
    settings = get_settings()
    created = 0
    with SessionLocal() as db:
        workspaces: dict[str, Workspace] = {}
        for slug, name in WORKSPACES:
            before = db.scalar(select(Workspace).where(Workspace.slug == slug))
            workspaces[slug] = _ensure_workspace(db, slug, name)
            if before is None:
                created += 1
        for email, display, slug, role, groups in USERS:
            user = db.scalar(select(User).where(User.email == email))
            if user is None:
                user = User(
                    email=email,
                    display_name=display,
                    password_hash=hash_password(DEMO_PASSWORD),
                )
                db.add(user)
                db.flush()
                created += 1
            bind_context(db, workspace_id=workspaces[slug].id, user_id=user.id)
            existing = db.scalar(
                select(Membership).where(
                    Membership.workspace_id == workspaces[slug].id,
                    Membership.user_id == user.id,
                )
            )
            if existing is None:
                db.add(
                    Membership(
                        workspace_id=workspaces[slug].id,
                        user_id=user.id,
                        role=role,
                        groups=list(groups),
                    )
                )
                created += 1
            elif groups and not existing.groups:
                # Backfill grants on databases seeded before groups existed.
                existing.groups = list(groups)
            # Flush under this membership's RLS context before rebinding.
            db.flush()
        db.commit()

        # Demo corpus (Northwind only; Contoso stays empty to prove isolation).
        from app.muse.seed_data import seed_workspace_content

        owner_row = db.scalar(select(User).where(User.email == "owner@northwind.demo"))
        if owner_row is not None:
            bind_context(
                db,
                workspace_id=workspaces["northwind-demo"].id,
                user_id=owner_row.id,
            )
            seed_workspace_content(db, workspaces["northwind-demo"].id, owner_row.id)

        # Expiring local sign-in link for the demo owner (console only).
        owner = db.scalar(select(User).where(User.email == "owner@northwind.demo"))
        raw = new_token()
        link = MagicLink(
            user_id=owner.id,  # type: ignore[union-attr]
            workspace_id=workspaces["northwind-demo"].id,
            token_hash=token_hash(raw),
            expires_at=datetime.now(UTC) + timedelta(minutes=15),
        )
        db.add(link)
        db.commit()

    origin = settings.app_origin.rstrip("/")
    print("Muse demo seed complete (fixture mode, synthetic records).")
    print("Workspaces: northwind-demo, contoso-demo")
    print("Accounts (local demo password): DemoPass!123")
    for email, _, _, role, _groups in USERS:
        print(f"  {email}  ({role})")
    print(f"Sign-in link (15 min, local console only): {origin}/login?token={raw}")
    print(f"Or open {origin} and sign in with owner@northwind.demo")
    print(f"New rows created this run: {created}")
    return 0


def create_user(
    email: str,
    password: str,
    workspace_slug: str,
    role: str,
    groups: list[str] | None = None,
) -> int:
    # Operator bootstrap, not signup: runs only with shell access to the
    # deployment, so it is allowed in every mode (HTTP signup stays off).
    init_db()
    with SessionLocal() as db:
        ws, name = None, workspace_slug
        ws = db.scalar(select(Workspace).where(Workspace.slug == workspace_slug))
        if ws is None:
            ws = Workspace(slug=workspace_slug, name=name)
            db.add(ws)
            db.flush()
        user = db.scalar(select(User).where(User.email == email.lower()))
        if user is None:
            user = User(
                email=email.lower(),
                display_name="",
                password_hash=hash_password(password),
            )
            db.add(user)
            db.flush()
        bind_context(db, workspace_id=ws.id, user_id=user.id)
        membership = db.scalar(
            select(Membership).where(
                Membership.workspace_id == ws.id, Membership.user_id == user.id
            )
        )
        if membership is None:
            db.add(
                Membership(
                    workspace_id=ws.id,
                    user_id=user.id,
                    role=role,
                    groups=list(groups or []),
                )
            )
        workspace_id = str(ws.id)
        db.commit()
    print(f"user {email} ready in workspace {workspace_slug} as {role}")
    print(f"workspace_id: {workspace_id}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="muse")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("seed-demo", help="seed two isolated demo workspaces (local fixture only)")
    cu = sub.add_parser("create-user", help="bootstrap a user (operator CLI, any mode)")
    cu.add_argument("email")
    cu.add_argument("password")
    cu.add_argument("workspace_slug")
    cu.add_argument("role", choices=["owner", "operator", "viewer"])
    cu.add_argument("groups", nargs="?", default=None, help="comma-separated support groups")
    args = parser.parse_args(argv)
    if args.command == "seed-demo":
        return seed_demo()
    groups = [g.strip() for g in args.groups.split(",") if g.strip()] if args.groups else None
    return create_user(args.email, args.password, args.workspace_slug, args.role, groups)


if __name__ == "__main__":
    raise SystemExit(main())
