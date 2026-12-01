"""Formatos da ingestão (docs/contrato.md, seção 5) e rótulos usados no painel."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Severity = Literal["BLOQUEIA", "AJUSTA"]
Timing = Literal["corrigir_agora", "proxima_parte", "oportunidade", "debito_tecnico"]
Origin = Literal["introduzido", "pre_existente"]
Source = Literal["negocio", "seguranca", "arquitetura", "acoplamento", "excesso", "testes", "engdocs", "regras"]
Kind = Literal["inline", "general", "report_only", "dropped"]
Status = Literal["posted", "skipped", "failed"]
SkipReason = Literal[
    "repo_nao_configurado", "base_fora_do_escopo", "ja_revisado", "sem_codigo_de_producao",
    "nada_novo", "diff_grande", "orcamento", "trigger_comando", "draft",
]
Verdict = Literal["entrega", "parcial", "diverge", "sem_tarefa"]

SOURCE_LABELS = {
    "negocio": "Negócio", "seguranca": "Segurança", "arquitetura": "Arquitetura",
    "acoplamento": "Acoplamento", "excesso": "Excesso de engenharia", "testes": "Testes",
    "engdocs": "Eng-docs", "regras": "Regras do time",
}
SEVERITY_LABELS = {"BLOQUEIA": "Bloqueia", "AJUSTA": "Ajusta"}
TIMING_LABELS = {
    "corrigir_agora": "Corrigir agora", "proxima_parte": "Próxima parte",
    "oportunidade": "Oportunidade agora", "debito_tecnico": "Débito técnico",
}
SKIP_LABELS = {
    "repo_nao_configurado": "Repo não configurado", "base_fora_do_escopo": "Base fora do escopo",
    "ja_revisado": "Já revisado", "sem_codigo_de_producao": "Sem código de produção",
    "nada_novo": "Nada novo", "diff_grande": "Diff grande", "orcamento": "Orçamento",
    "trigger_comando": "Só por comando", "draft": "Draft",
}


class Counterpoint(BaseModel):
    argument: str = ""
    why_it_fails: str = ""


class FindingIn(BaseModel):
    key: str = Field(min_length=1, max_length=20)
    kind: Kind
    path: str | None = None
    line: int | None = None
    start_line: int | None = None
    severity: Severity | None = None
    timing: Timing | None = None
    origin: Origin | None = None
    source: Source | None = None
    title: str | None = None
    rule: str | None = None
    body: str | None = None
    evidence: str | None = None
    customer_impact: str | None = None
    counterpoint: Counterpoint | None = None
    comment_id: int | None = None


class Metrics(BaseModel):
    cost_usd: float | None = None
    duration_ms: int | None = None
    num_turns: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_creation_tokens: int | None = None


class Delivery(BaseModel):
    verdict: Verdict
    reason: str = ""


class RunIn(BaseModel):
    run_key: str = Field(min_length=3)
    repo: str = Field(pattern=r"^[\w.-]+/[\w.-]+$")
    pr_number: int
    pr_title: str | None = None
    pr_author: str | None = None
    base_ref: str | None = None
    head_sha: str | None = None
    previous_sha: str | None = None
    team: str | None = None
    trigger: Literal["auto", "comando"] | None = None
    mode: Literal["full", "incremental"] | None = None
    status: Status
    skip_reason: SkipReason | None = None
    tier: str | None = None
    model: str | None = None
    effort: str | None = None
    lines_changed: int | None = None
    files_changed: int | None = None
    metrics: Metrics = Metrics()
    review_id: int | None = None
    review_url: str | None = None
    event: Literal["COMMENT", "APPROVE"] | None = None
    summary: str | None = None
    delivery: Delivery | None = None
    clickup_task: str | None = None
    findings: list[FindingIn] = []


RUN_COLUMNS = (
    "run_key", "repo", "pr_number", "pr_title", "pr_author", "base_ref", "head_sha", "previous_sha",
    "team", "trigger", "mode", "status", "skip_reason", "tier", "model", "effort",
    "lines_changed", "files_changed", "cost_usd", "duration_ms", "num_turns", "input_tokens",
    "output_tokens", "cache_read_tokens", "cache_creation_tokens", "review_id", "review_url",
    "event", "summary", "delivery_verdict", "delivery_reason", "clickup_task",
)

FINDING_COLUMNS = (
    "run_id", "key", "kind", "path", "line", "start_line", "severity", "timing", "origin", "source",
    "title", "rule", "body", "evidence", "customer_impact", "counter_argument", "counter_why_fails",
    "comment_id", "comment_url",
)


def comment_url(repo: str, pr_number: int, kind: str, comment_id: int | None, review_url: str | None) -> str | None:
    if kind == "inline" and comment_id:
        return f"https://github.com/{repo}/pull/{pr_number}#discussion_r{comment_id}"
    if kind == "general":
        return review_url
    return None


def save_run(conn, run: RunIn) -> tuple[int, int]:
    """Grava (ou regrava, mesmo run_key) a execução e seus findings, preservando sinais já coletados."""
    from . import db

    values = {
        **run.model_dump(include=set(RUN_COLUMNS) - {"cost_usd", "duration_ms", "num_turns", "input_tokens",
                                                     "output_tokens", "cache_read_tokens", "cache_creation_tokens",
                                                     "delivery_verdict", "delivery_reason"}),
        **run.metrics.model_dump(),
        "delivery_verdict": run.delivery.verdict if run.delivery else None,
        "delivery_reason": run.delivery.reason if run.delivery else None,
    }
    cols = ", ".join(RUN_COLUMNS)
    params = ", ".join(f":{c}" for c in RUN_COLUMNS)
    updates = ", ".join(f"{c} = excluded.{c}" for c in RUN_COLUMNS if c != "run_key")
    fcols = ", ".join(FINDING_COLUMNS)
    fparams = ", ".join("?" for _ in FINDING_COLUMNS)
    fupdates = ", ".join(f"{c} = excluded.{c}" for c in FINDING_COLUMNS if c not in ("run_id", "key"))

    with db.tx(conn):
        run_id = conn.execute(
            f"INSERT INTO runs ({cols}) VALUES ({params}) "
            f"ON CONFLICT (run_key) DO UPDATE SET {updates}, backfilled = 0 RETURNING id",
            values,
        ).fetchone()[0]
        keys = [f.key for f in run.findings]
        conn.execute(
            f"DELETE FROM findings WHERE run_id = ? AND key NOT IN ({', '.join('?' for _ in keys) or 'NULL'})",
            (run_id, *keys),
        )
        for f in run.findings:
            cp = f.counterpoint
            conn.execute(
                f"INSERT INTO findings ({fcols}) VALUES ({fparams}) "
                f"ON CONFLICT (run_id, key) DO UPDATE SET {fupdates}, backfilled = 0",
                (run_id, f.key, f.kind, f.path, f.line, f.start_line, f.severity, f.timing, f.origin, f.source,
                 f.title, f.rule, f.body, f.evidence, f.customer_impact,
                 cp.argument if cp else None, cp.why_it_fails if cp else None, f.comment_id,
                 comment_url(run.repo, run.pr_number, f.kind, f.comment_id, run.review_url)),
            )
        conn.execute(
            "INSERT INTO pull_requests (repo, pr_number, head_sha) VALUES (?, ?, ?) "
            "ON CONFLICT (repo, pr_number) DO NOTHING",
            (run.repo, run.pr_number, run.head_sha),
        )
    return run_id, len(run.findings)
