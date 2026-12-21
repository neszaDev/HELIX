import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.cli.seed import seed_demo, seed_demo_baseline, seed_demo_documents
from app.core.config import get_settings
from app.modules.auth.models import User
from app.modules.evaluations.corpus import corpus_index, corpus_pages
from app.modules.evaluations.models import EvaluationResult, EvaluationRun
from app.modules.evaluations.runner import load_dataset
from app.modules.rag.retrieve import retrieve
from tests.conftest import make_member, signed_in

pytestmark = pytest.mark.anyio
EVALS = "/api/v1/evaluations"
BODY = {"dataset": "helix-core"}


@pytest.fixture
async def admin(client: AsyncClient, org_a: User) -> AsyncClient:
    return await signed_in(client, org_a)


def test_dataset_is_valid() -> None:
    ds = load_dataset("helix-core")
    ids = [c.id for c in ds.cases]
    assert len(ids) == len(set(ids))
    positives = [c for c in ds.cases if c.category == "retrieval"]
    negatives = [c for c in ds.cases if c.category == "negative"]
    assert len(positives) >= 40 and len(negatives) >= 8
    pages = corpus_pages()
    for case in positives:
        assert case.expected and case.facts, case.id
        texts = [pages[ref] for ref in case.expected]  # KeyError = ref not in corpus
        assert all(any(f.lower() in t.lower() for t in texts) for f in case.facts), case.id
    assert all(not c.expected for c in negatives)
    assert ds.version.startswith("1-") and len(ds.version) <= 20


async def test_in_memory_index_matches_db_retrieval(db: AsyncSession) -> None:
    demo = await seed_demo(db)
    await seed_demo_documents(db, demo)
    s = get_settings()
    index = corpus_index(s.chunk_tokens, s.chunk_overlap)
    for case in load_dataset("helix-core").cases[:12]:
        from_db = [r.text for r in await retrieve(db, demo.org.id, case.question, 5)]
        assert [hit.text for hit in index.search(case.question, 5)] == from_db, case.id


async def test_run_eval_persists_run_and_results(admin: AsyncClient, db: AsyncSession) -> None:
    r = await admin.post(EVALS, json={**BODY, "config_overrides": {"top_k": 3, "threshold": 0.5}})
    assert r.status_code == 201, r.text
    run = r.json()
    assert run["status"] == "COMPLETED" and run["dataset_name"] == "helix-core"
    assert run["config"]["top_k"] == 3 and run["config"]["threshold"] == 0.5
    summary = run["summary"]
    for key in (
        "recall_at_k",
        "precision_at_k",
        "mrr",
        "context_recall",
        "context_precision",
        "negative_rejection",
    ):
        assert 0.0 <= summary[key] <= 1.0, key
    assert summary["cases"] == 60 and summary["threshold_sweep"]
    count = await db.scalar(select(func.count()).select_from(EvaluationResult))
    assert count == 60
    detail = (await admin.get(f"{EVALS}/{run['id']}")).json()
    assert len(detail["results"]) == 60 and detail["baseline_delta"] is None
    listed = (await admin.get(EVALS)).json()
    assert [i["id"] for i in listed["items"]] == [run["id"]]


async def test_eval_rejects_bad_overrides(admin: AsyncClient) -> None:
    for overrides in (
        {"chunk_size": 400, "overlap": 400},
        {"top_k": 0},
        {"threshold": 1.5},
        {"nope": 1},
    ):
        r = await admin.post(EVALS, json={**BODY, "config_overrides": overrides})
        assert r.status_code == 422, overrides
    assert (await admin.post(EVALS, json={"dataset": "other"})).status_code == 422


async def test_eval_admin_only(client: AsyncClient, db: AsyncSession) -> None:
    employee = await make_member(db, "Org E", "emp@e.test", role="EMPLOYEE")
    await signed_in(client, employee)
    assert (await client.post(EVALS, json=BODY)).status_code == 403
    assert (await client.get(EVALS)).status_code == 403


async def test_concurrent_eval_runs_one_wins(admin: AsyncClient, db: AsyncSession) -> None:
    results = await asyncio.gather(admin.post(EVALS, json=BODY), admin.post(EVALS, json=BODY))
    assert sorted(r.status_code for r in results) == [201, 409]
    conflict = next(r for r in results if r.status_code == 409)
    assert conflict.json()["code"] == "evaluation_running"
    assert await db.scalar(select(func.count()).select_from(EvaluationRun)) == 1


async def test_stale_running_eval_is_reaped(
    admin: AsyncClient, db: AsyncSession, org_a: User
) -> None:
    db.add(
        EvaluationRun(
            organization_id=org_a.organization_id,
            dataset_name="helix-core",
            dataset_version="1-x",
            config={},
            status="RUNNING",
            started_at=datetime.now(UTC) - timedelta(minutes=11),
        )
    )
    await db.commit()
    assert (await admin.post(EVALS, json=BODY)).status_code == 201
    stale = await db.scalar(select(EvaluationRun).where(EvaluationRun.dataset_version == "1-x"))
    assert stale is not None and stale.status == "FAILED"


async def test_eval_cross_org_404(client: AsyncClient, org_a: User, org_b: User) -> None:
    await signed_in(client, org_a)
    run = (await client.post(EVALS, json=BODY)).json()
    client.cookies.clear()
    await signed_in(client, org_b)
    r = await client.get(f"{EVALS}/{run['id']}")
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    assert (await client.get(EVALS)).json()["items"] == []


async def test_eval_detail_has_baseline_delta(admin: AsyncClient, db: AsyncSession) -> None:
    base = (await admin.post(EVALS, json=BODY)).json()
    await db.execute(
        update(EvaluationRun).where(EvaluationRun.id == base["id"]).values(is_baseline=True)
    )
    await db.commit()
    run = (await admin.post(EVALS, json={**BODY, "config_overrides": {"top_k": 1}})).json()
    delta = (await admin.get(f"{EVALS}/{run['id']}")).json()["baseline_delta"]
    assert delta["baseline_id"] == base["id"]
    assert delta["recall_at_k"] == pytest.approx(
        run["summary"]["recall_at_k"] - base["summary"]["recall_at_k"]
    )


async def test_mark_baseline_moves_the_flag(admin: AsyncClient) -> None:
    first = (await admin.post(EVALS, json=BODY)).json()
    second = (await admin.post(EVALS, json={**BODY, "config_overrides": {"top_k": 1}})).json()
    assert (await admin.post(f"{EVALS}/{first['id']}/baseline")).json()["is_baseline"] is True
    r = await admin.post(f"{EVALS}/{second['id']}/baseline")
    assert r.status_code == 200 and r.json()["is_baseline"] is True
    flags = {i["id"]: i["is_baseline"] for i in (await admin.get(EVALS)).json()["items"]}
    assert flags == {first["id"]: False, second["id"]: True}


async def test_eval_runs_are_rate_limited_per_org(
    admin: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.evaluations import router as eval_router

    monkeypatch.setattr(eval_router, "EVAL_LIMIT", 2)
    for _ in range(2):
        assert (await admin.post(EVALS, json=BODY)).status_code == 201
    r = await admin.post(EVALS, json=BODY)
    assert r.status_code == 429 and r.json()["code"] == "rate_limited"
    assert len((await admin.get(EVALS)).json()["items"]) == 2


async def test_demo_baseline_is_seeded_once_and_locked(
    client: AsyncClient, db: AsyncSession
) -> None:
    demo = await seed_demo(db)
    assert await seed_demo_baseline(db, demo) is True
    assert await seed_demo_baseline(db, demo) is False
    base = await db.scalar(select(EvaluationRun).where(EvaluationRun.is_baseline.is_(True)))
    assert base is not None and base.organization_id == demo.org.id
    assert base.config["threshold"] == get_settings().similarity_threshold
    await client.post("/api/v1/auth/demo", json={"role": "ADMIN"})
    client.headers["X-CSRF-Token"] = client.cookies["helix_csrf"]
    run = (await client.post(EVALS, json={**BODY, "config_overrides": {"top_k": 1}})).json()
    assert run["status"] == "COMPLETED"
    r = await client.post(f"{EVALS}/{run['id']}/baseline")
    assert r.status_code == 403 and r.json()["code"] == "demo_restricted"
    detail = (await client.get(f"{EVALS}/{run['id']}")).json()
    assert detail["baseline_delta"]["baseline_id"] == str(base.id)
