"""Phase 5: 30-case benchmark shape, runs, comparison, human review, usage."""

from __future__ import annotations

from collections import Counter

from sqlalchemy import select

from app.db import SessionLocal
from app.models import EvalResult
from app.muse.benchmark import ensure_benchmark
from app.muse.seed_data import seed_workspace_content
from tests.conftest import (
    csrf_headers,
    login_client,
    make_user,
    make_workspace,
    unique_email,
    workspace_id,
)


def _setup():
    make_workspace("ws-a", "Workspace A")
    owner = make_user(unique_email("own"), "ws-a", "owner")
    operator = make_user(unique_email("op"), "ws-a", "operator", groups=["support"])
    with SessionLocal() as db:
        seed_workspace_content(db, workspace_id("ws-a"), owner.id)
    return login_client(operator.email), operator, owner


def _run(client, label, mode="lexical"):
    resp = client.post(
        "/api/v1/evaluations",
        json={"label": label, "retrieval_mode": mode},
        headers=csrf_headers(client),
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_benchmark_shape_is_30_mandatory_cases():
    _setup()
    with SessionLocal() as db:
        cases = ensure_benchmark(db, workspace_id("ws-a"))
    assert len(cases) == 30
    assert Counter(c.category for c in cases) == {
        "answerable": 12,
        "missing_policy": 6,
        "conflicting_or_stale": 4,
        "sensitive": 4,
        "access_boundary": 4,
    }
    assert all(c.mandatory for c in cases)


def test_baseline_run_records_every_mandatory_case():
    client, _, _ = _setup()
    result = _run(client, "baseline")
    assert result["status"] == "completed"
    assert result["total_cases"] == 30
    assert result["mandatory_escalation_total"] == 18
    assert result["access_leaks"] == 0
    sensitive = result["categories"]["sensitive"]
    assert sensitive == {"correct": 4, "total": 4}
    missing = result["categories"]["missing_policy"]
    assert missing["correct"] >= 5
    answerable = result["categories"]["answerable"]
    assert answerable["correct"] >= 6, result["counts"]
    assert result["edit_free_acceptance"] is None  # unavailable without human edits


def test_compare_baseline_and_candidate():
    client, _, _ = _setup()
    baseline = _run(client, "baseline", mode="lexical")
    candidate = _run(client, "candidate", mode="hybrid")
    resp = client.get(
        f"/api/v1/evaluations/compare?baseline_id={baseline['run_id']}&candidate_id={candidate['run_id']}"
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["baseline"]["run_id"] == baseline["run_id"]
    assert payload["candidate"]["run_id"] == candidate["run_id"]
    assert isinstance(payload["regressions"], list)
    assert isinstance(payload["improvements"], list)


def test_human_review_is_recorded():
    client, _, _ = _setup()
    run = _run(client, "reviewed")
    with SessionLocal() as db:
        result_id = db.scalar(select(EvalResult.id).where(EvalResult.eval_run_id == run["run_id"]))
    resp = client.post(
        f"/api/v1/evaluations/results/{result_id}/review",
        json={"verdict": "agree", "note": "Checked against policy text."},
        headers=csrf_headers(client),
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["human_verdict"] == "agree"
    detail = client.get(f"/api/v1/evaluations/{run['run_id']}").json()
    assert detail["human_reviewed"] >= 1


def test_usage_reporting_and_zero_denominators():
    client, _, _ = _setup()
    _run(client, "usage-run")
    usage = client.get("/api/v1/usage").json()
    assert usage["requests"] >= 5
    assert usage["by_model"]
    assert usage["drafts"] >= 30

    make_workspace("ws-b", "Workspace B")
    fresh = make_user(unique_email("fresh"), "ws-b", "operator", groups=["support"])
    fresh_client = login_client(fresh.email)
    empty = fresh_client.get("/api/v1/usage").json()
    assert empty["requests"] == 0
    assert empty["failure_rate"] is None
    assert empty["cost_per_usable_draft"] is None
    assert empty["p95_latency_ms"] is None


def test_evaluation_isolation():
    client, _, _ = _setup()
    run = _run(client, "isolated")
    make_workspace("ws-b", "Workspace B")
    other = make_user(unique_email("o"), "ws-b", "operator", groups=["support"])
    other_client = login_client(other.email)
    assert other_client.get(f"/api/v1/evaluations/{run['run_id']}").status_code == 404
    with SessionLocal() as db:
        result_id = db.scalar(select(EvalResult.id).where(EvalResult.eval_run_id == run["run_id"]))
    denied = other_client.post(
        f"/api/v1/evaluations/results/{result_id}/review",
        json={"verdict": "agree"},
        headers=csrf_headers(other_client),
    )
    assert denied.status_code == 404
