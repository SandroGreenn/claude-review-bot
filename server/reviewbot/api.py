"""API de ingestão: recebe o resultado de cada execução do workflow de review."""

from __future__ import annotations

import hmac
import json
import os
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, status
from pydantic import BaseModel, Field

from . import db

Category = Literal[
    "bug", "security", "performance", "data-integrity", "concurrency",
    "error-handling", "tests", "maintainability", "other",
]
Severity = Literal["critical", "high", "medium", "low"]


class Finding(BaseModel):
    id: str = Field(min_length=1, max_length=20)
    path: str
    line: int | None = None
    category: Category
    severity: Severity
    confidence: float = Field(ge=0, le=1)
    title: str
    commented: bool = False
    learning_refs: list[str] = []


class Review(BaseModel):
    summary: str = ""
    risk: Literal["low", "medium", "high"] | None = None
    findings: list[Finding] = []


class Metrics(BaseModel):
    cost_usd: float | None = None
    duration_ms: int | None = None
    num_turns: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_creation_tokens: int | None = None
    is_error: bool | None = None


class RunIn(BaseModel):
    run_key: str
    repo: str = Field(pattern=r"^[\w.-]+/[\w.-]+$")
    pr_number: int
    head_sha: str
    pr_author: str | None = None
    pr_title: str | None = None
    base_ref: str | None = None
    additions: int | None = None
    deletions: int | None = None
    changed_files: int | None = None
    model: str | None = None
    conclusion: str | None = None
    metrics: Metrics = Metrics()
    review: Review | None = None  # None quando a action falhou antes de produzir saída estruturada


RUN_COLUMNS = (
    "run_key", "repo", "pr_number", "head_sha", "pr_author", "pr_title", "base_ref",
    "additions", "deletions", "changed_files", "model", "conclusion", "summary", "risk",
    "cost_usd", "duration_ms", "num_turns", "input_tokens", "output_tokens",
    "cache_read_tokens", "cache_creation_tokens", "is_error",
)


def save_run(conn, run: RunIn) -> tuple[int, int]:
    """Grava (ou regrava, se o mesmo run_key chegar de novo) a execução e seus findings."""
    m = run.metrics
    values = {
        **run.model_dump(include={"run_key", "repo", "pr_number", "head_sha", "pr_author", "pr_title",
                                  "base_ref", "additions", "deletions", "changed_files", "model", "conclusion"}),
        "summary": run.review.summary if run.review else None,
        "risk": run.review.risk if run.review else None,
        **m.model_dump(exclude={"is_error"}),
        "is_error": None if m.is_error is None else int(m.is_error),
    }
    cols = ", ".join(RUN_COLUMNS)
    params = ", ".join(f":{c}" for c in RUN_COLUMNS)
    updates = ", ".join(f"{c} = excluded.{c}" for c in RUN_COLUMNS if c != "run_key")
    findings = run.review.findings if run.review else []

    with db.tx(conn):
        run_id = conn.execute(
            f"INSERT INTO review_runs ({cols}) VALUES ({params}) "
            f"ON CONFLICT (run_key) DO UPDATE SET {updates} RETURNING id",
            values,
        ).fetchone()[0]
        conn.execute("DELETE FROM findings WHERE run_id = ?", (run_id,))
        conn.executemany(
            "INSERT INTO findings (run_id, finding_key, path, line, category, severity, confidence, title,"
            " commented, learning_refs) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (run_id, finding_key) DO NOTHING",
            [
                (run_id, f.id, f.path, f.line, f.category, f.severity, f.confidence, f.title,
                 int(f.commented), json.dumps(f.learning_refs))
                for f in findings
            ],
        )
        conn.execute(
            "INSERT INTO pull_requests (repo, pr_number) VALUES (?, ?) ON CONFLICT DO NOTHING",
            (run.repo, run.pr_number),
        )
    return run_id, len(findings)


def create_app(db_file: str | None = None, ingest_token: str | None = None) -> FastAPI:
    token = ingest_token or os.environ.get("INGEST_TOKEN")
    if not token:
        raise RuntimeError("INGEST_TOKEN não configurado")
    path = db_file or db.db_path()
    init_conn = db.connect(path)
    db.init(init_conn)
    init_conn.close()

    app = FastAPI(title="claude-review-bot metrics", docs_url=None, redoc_url=None)

    def conn_dep():
        conn = db.connect(path)
        try:
            yield conn
        finally:
            conn.close()

    def auth(authorization: str = Header(default="")) -> None:
        scheme, _, given = authorization.partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(given.encode(), token.encode()):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "token inválido")

    @app.get("/healthz")
    def healthz(conn=Depends(conn_dep)):
        conn.execute("SELECT 1").fetchone()
        return {"ok": True}

    @app.post("/v1/runs", status_code=status.HTTP_201_CREATED, dependencies=[Depends(auth)])
    def ingest(run: RunIn, conn=Depends(conn_dep)):
        run_id, n = save_run(conn, run)
        return {"run_id": run_id, "findings": n}

    return app


def app_factory() -> FastAPI:  # usado pelo uvicorn: `uvicorn --factory reviewbot.api:app_factory`
    return create_app()
