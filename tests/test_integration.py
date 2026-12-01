"""Integração entre as duas partes: o que o CI (context/) produz é o que o hub (hub/) entende."""

import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
CONTEXT = ROOT / "context"
PLUGIN = CONTEXT / "plugins" / "org-review"
sys.path.insert(0, str(PLUGIN / "scripts"))
sys.path.insert(0, str(ROOT / "hub"))

import publish  # noqa: E402
from reviewhub import context_sync, db, signals  # noqa: E402
from reviewhub.api import create_app  # noqa: E402

RUN_KEY = "minha-org/greenn-back#777#1"
PLAN = {
    "repo": "minha-org/greenn-back", "pr_number": 42, "pr_title": "Ajusta split", "pr_author": "dev1",
    "base_ref": "main", "head_sha": "a" * 40, "previous_sha": None, "team": "techfin", "trigger": "auto",
    "mode": "full", "review_mode": "completa", "lines_changed": 120, "files_changed": 3,
    "tier": {"name": "medium", "model": "claude-sonnet-5-5", "effort": "medium", "max_budget_usd": 3.0},
}
COUNTER = {"argument": "o total é recalculado", "why_it_fails": "só na exibição"}
OUTPUT = {
    "summary": "Um problema de arredondamento no split.",
    "delivery": {"verdict": "entrega", "reason": "faz o que a tarefa pede"},
    "comments": [
        {"path": "src/fee.py", "line": 10, "start_line": None, "body": "Arredonda antes de somar, @fulano.",
         "severity": "BLOQUEIA", "timing": "corrigir_agora", "origin": "introduzido", "source": "negocio",
         "title": "Arredondamento antes da soma", "rule": "global/dinheiro-float", "evidence": "round(x, 2)",
         "customer_impact": "seller recebe menos", "counterpoint": COUNTER},
        {"path": "src/fee.py", "line": 300, "start_line": None, "body": "Fora do diff.",
         "severity": "AJUSTA", "timing": "oportunidade", "origin": "introduzido", "source": "testes",
         "title": "Teste do caso zero", "rule": None, "evidence": "-", "customer_impact": "-",
         "counterpoint": COUNTER},
        {"path": "src/legacy.py", "line": 5, "start_line": None, "body": "Já existia.",
         "severity": "AJUSTA", "timing": "debito_tecnico", "origin": "pre_existente", "source": "arquitetura",
         "title": "Legado acoplado", "rule": None, "evidence": "-", "customer_impact": "-",
         "counterpoint": COUNTER},
    ],
    "general": [
        {"body": "Faltou idempotência no repasse.", "severity": "BLOQUEIA", "timing": "corrigir_agora",
         "origin": "introduzido", "source": "regras", "title": "Repasse sem idempotência",
         "rule": "techfin/idempotencia-repasse", "evidence": "-", "customer_impact": "repasse duplicado",
         "counterpoint": COUNTER},
    ],
    "report_markdown": "relatório",
}
DIFF = {"src/fee.py": {n: n for n in range(1, 40)}}


def test_publish_payload_is_accepted_by_hub(tmp_path):
    placed = publish.place_findings(OUTPUT, DIFF, ["tests/*"], max_inline=25)
    kinds = {f["key"]: f["kind"] for f in placed}
    assert kinds == {"C1": "inline", "G1": "general", "R1": "report_only", "G2": "general"}

    body = publish.build_body(PLAN, OUTPUT, placed, RUN_KEY)
    assert "@​fulano" not in body  # menção do inline não aparece no corpo; a do inline é neutralizada no texto dele
    assert "@​fulano" in next(f for f in placed if f["key"] == "C1")["body"]

    # O hub separa os itens gerais do corpo pelo marcador e lê os metadados de cada um.
    items = signals.split_general_items(body)
    assert set(items) == {"G1", "G2"}
    markers = {m["id"]: m for m in signals.parse_markers(body) if m.get("id")}
    assert markers["G2"]["rule"] == "techfin/idempotencia-repasse"
    assert markers["G2"]["team"] == "techfin"
    assert signals.head_markers(body)  # marcador de cabeçalho com o head revisado

    payload = publish.build_payload(
        PLAN, RUN_KEY, "posted", metrics={"cost_usd": 0.9, "duration_ms": 1000},
        review={"id": 99, "html_url": "https://github.com/x"}, event="COMMENT", output=OUTPUT, placed=placed)

    app = create_app(db_file=str(tmp_path / "r.db"), ingest_token="t", web_dir=str(ROOT / "hub" / "web"))
    client = TestClient(app)
    resp = client.post("/v1/runs", json=payload, headers={"Authorization": "Bearer t"})
    assert resp.status_code == 201, resp.text
    assert resp.json()["findings"] == 4

    skip = publish.build_payload({**PLAN, "tier": None}, RUN_KEY + "-skip", "skipped", skip_reason="nada_novo")
    assert client.post("/v1/runs", json=skip, headers={"Authorization": "Bearer t"}).status_code == 201


def test_hub_reads_real_context_repo(tmp_path):
    conn = db.connect(str(tmp_path / "r.db"))
    db.init(conn)
    context_sync.load(conn, CONTEXT, "https://github.com/minha-org/review-context")
    repos = {r["name"]: r for r in conn.execute("SELECT * FROM context_repos")}
    assert "minha-org/greenn-back" in repos and "minha-org/greenn-adm" in repos
    rule_ids = {r["id"] for r in conn.execute("SELECT id FROM context_rules")}
    assert "global/dinheiro-float" in rule_ids
    assert "techfin/idempotencia-repasse" in rule_ids
