import json

import httpx
import pytest
from fastapi.testclient import TestClient

from reviewbot import collector, db, learnings
from reviewbot.api import create_app
from reviewbot.github import GitHub

TOKEN = "test-token"
RUN_KEY = "acme/api#123#1"


def payload(**over):
    base = {
        "run_key": RUN_KEY,
        "repo": "acme/api",
        "pr_number": 42,
        "head_sha": "abc123",
        "pr_author": "dev1",
        "pr_title": "Ajusta cálculo de taxa",
        "additions": 30,
        "deletions": 5,
        "changed_files": 3,
        "model": "claude-opus-5-5",
        "conclusion": "success",
        "metrics": {"cost_usd": 0.42, "duration_ms": 95000, "num_turns": 12,
                    "input_tokens": 1000, "output_tokens": 800, "is_error": False},
        "review": {
            "summary": "Dois problemas reais.",
            "risk": "high",
            "findings": [
                {"id": "F1", "path": "src/fee.py", "line": 10, "category": "bug", "severity": "high",
                 "confidence": 0.9, "title": "Arredondamento antes da soma", "commented": True,
                 "learning_refs": ["learnings/global/dinheiro.md"]},
                {"id": "F2", "path": "src/fee.py", "line": 30, "category": "maintainability",
                 "severity": "low", "confidence": 0.8, "title": "Função longa", "commented": True},
                {"id": "F3", "path": "src/x.py", "line": 1, "category": "other", "severity": "low",
                 "confidence": 0.4, "title": "Talvez renomear", "commented": False},
            ],
        },
    }
    base.update(over)
    return base


@pytest.fixture
def db_file(tmp_path):
    return str(tmp_path / "reviews.db")


@pytest.fixture
def client(db_file):
    return TestClient(create_app(db_file=db_file, ingest_token=TOKEN))


def auth():
    return {"Authorization": f"Bearer {TOKEN}"}


def test_ingest_requires_token(client):
    assert client.post("/v1/runs", json=payload()).status_code == 401
    assert client.post("/v1/runs", json=payload(), headers={"Authorization": "Bearer nope"}).status_code == 401


def test_ingest_is_idempotent(client, db_file):
    r1 = client.post("/v1/runs", json=payload(), headers=auth())
    assert r1.status_code == 201, r1.text
    assert r1.json()["findings"] == 3
    r2 = client.post("/v1/runs", json=payload(conclusion="failure"), headers=auth())
    assert r2.json()["run_id"] == r1.json()["run_id"]

    conn = db.connect(db_file)
    assert conn.execute("SELECT COUNT(*) FROM review_runs").fetchone()[0] == 1
    assert conn.execute("SELECT conclusion FROM review_runs").fetchone()[0] == "failure"
    assert conn.execute("SELECT COUNT(*) FROM findings").fetchone()[0] == 3


def test_ingest_without_review_output(client):
    r = client.post("/v1/runs", json=payload(review=None, conclusion="failure"), headers=auth())
    assert r.status_code == 201
    assert r.json()["findings"] == 0


def test_ingest_rejects_invalid_confidence(client):
    bad = payload()
    bad["review"]["findings"][0]["confidence"] = 85
    assert client.post("/v1/runs", json=bad, headers=auth()).status_code == 422


def fake_github() -> GitHub:
    marker = lambda fid: f"Problema...\n\n<!-- review-bot run={RUN_KEY} id={fid} -->"
    comments = [
        {"id": 1001, "body": marker("F1"), "html_url": "https://github.com/acme/api/pull/42#c1001",
         "user": {"login": "claude[bot]", "type": "Bot"}, "reactions": {"+1": 2, "-1": 0}},
        {"id": 1002, "body": marker("F2"), "html_url": "https://github.com/acme/api/pull/42#c1002",
         "user": {"login": "claude[bot]", "type": "Bot"}, "reactions": {"+1": 0, "-1": 1}},
        {"id": 1003, "body": "Concordo, corrigido", "in_reply_to_id": 1001,
         "user": {"login": "dev1", "type": "User"}, "reactions": {}},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/repos/acme/api/pulls/42":
            return httpx.Response(200, json={"state": "closed", "merged_at": "2026-11-30T10:00:00Z",
                                             "closed_at": "2026-11-30T10:00:00Z"})
        if path == "/repos/acme/api/pulls/42/comments":
            return httpx.Response(200, json=comments)
        if path == "/graphql":
            nodes = [
                {"isResolved": True, "isOutdated": True, "comments": {"nodes": [{"databaseId": 1001}]}},
                {"isResolved": False, "isOutdated": False, "comments": {"nodes": [{"databaseId": 1002}]}},
            ]
            return httpx.Response(200, json={"data": {"repository": {"pullRequest": {"reviewThreads": {
                "pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": nodes}}}}})
        return httpx.Response(404, json={"message": f"unexpected {path}"})

    return GitHub("x", transport=httpx.MockTransport(handler))


def test_collector_links_feedback_and_outcomes(client, db_file):
    client.post("/v1/runs", json=payload(), headers=auth())
    conn = db.connect(db_file)
    assert collector.prs_to_check(conn, 30) == [("acme/api", 42)]

    linked = collector.collect_pr(conn, fake_github(), "acme/api", 42)
    assert linked == 2

    outcomes = dict(conn.execute("SELECT title, outcome FROM v_finding_outcome").fetchall())
    assert outcomes == {
        "Arredondamento antes da soma": "accepted",
        "Função longa": "rejected",
        "Talvez renomear": "not_posted",
    }
    fb = conn.execute("SELECT human_replies FROM finding_feedback WHERE comment_id = 1001").fetchone()
    assert fb[0] == 1
    assert conn.execute("SELECT state FROM pull_requests").fetchone()[0] == "merged"

    week = conn.execute("SELECT accepted, rejected, precision FROM v_precision_weekly").fetchone()
    assert tuple(week) == (1, 1, 0.5)


def test_sync_anthropic_cost(db_file):
    from types import SimpleNamespace as NS
    from datetime import datetime, timezone

    conn = db.connect(db_file)
    db.init(conn)
    item = NS(starting_at=datetime(2026, 11, 30, tzinfo=timezone.utc), group=NS(model="claude-opus-5-5"),
              cost=NS(amount="1234.5", list_amount="1300", requests=17))
    calls = {}

    class FakeCost:
        def list(self, **kw):
            calls.update(kw)
            return [item]

    fake = NS(beta=NS(organization=NS(analytics=NS(cost=FakeCost()))))
    assert collector.sync_anthropic_cost(conn, fake, "wrkspc_1") == 1
    assert calls["workspace_ids"] == ["wrkspc_1"] and calls["time_bucket_width"] == "1d"
    row = conn.execute("SELECT day, amount_usd, requests FROM anthropic_daily_cost").fetchone()
    assert tuple(row) == ("2026-11-30", 12.345, 17)


def test_learnings_report(client, db_file):
    client.post("/v1/runs", json=payload(), headers=auth())
    conn = db.connect(db_file)
    collector.collect_pr(conn, fake_github(), "acme/api", 42)
    report = learnings.build_report(conn, days=30, min_count=1)
    assert "acme/api · maintainability" in report
    assert "Arredondamento antes da soma" in report
    assert "`learnings/global/dinheiro.md` | 1 | 0" in report


def test_marker_regex():
    m = collector.MARKER_RE.search("texto\n<!-- review-bot run=org/repo#9#2 id=F12 -->")
    assert m.groups() == ("org/repo#9#2", "F12")
