import pytest
from fastapi.testclient import TestClient

from reviewhub import context_sync, db
from reviewhub.api import create_app
from reviewhub.fixtures import write_context

TOKEN = "test-token"
USER = {"X-Forwarded-User": "techlead"}
BEARER = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def db_file(tmp_path):
    return str(tmp_path / "reviews.db")


@pytest.fixture
def context_dir(tmp_path):
    return write_context(tmp_path / "context")


@pytest.fixture
def conn(db_file, context_dir):
    c = db.connect(db_file)
    db.init(c)
    context_sync.load(c, context_dir, "https://github.com/minha-org/review-context")
    yield c
    c.close()


@pytest.fixture
def client(conn, db_file, tmp_path):
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<!doctype html><title>painel</title>")
    return TestClient(create_app(db_file=db_file, ingest_token=TOKEN, web_dir=web, sync_on_start=False))


def payload(**over):
    base = {
        "run_key": "minha-org/greenn-back#123#1",
        "repo": "minha-org/greenn-back", "pr_number": 42, "pr_title": "Ajusta taxa", "pr_author": "ana-dev",
        "base_ref": "main", "head_sha": "a" * 40, "previous_sha": None,
        "team": "techfin", "trigger": "auto", "mode": "full", "status": "posted", "skip_reason": None,
        "tier": "medium", "model": "claude-sonnet-5-5", "effort": "medium",
        "lines_changed": 120, "files_changed": 4,
        "metrics": {"cost_usd": 0.8, "duration_ms": 400000, "num_turns": 20, "input_tokens": 1000,
                    "output_tokens": 9000, "cache_read_tokens": 800000, "cache_creation_tokens": 60000},
        "review_id": 9001, "review_url": "https://github.com/minha-org/greenn-back/pull/42#pullrequestreview-9001",
        "event": "COMMENT", "summary": "Risco médio.", "delivery": {"verdict": "entrega", "reason": "ok"},
        "clickup_task": "86abc",
        "findings": [
            {"key": "C1", "kind": "inline", "path": "src/fee.py", "line": 42, "severity": "BLOQUEIA",
             "timing": "corrigir_agora", "origin": "introduzido", "source": "negocio",
             "title": "Arredondamento antes da soma", "rule": "global/dinheiro-float",
             "body": "Arredonda antes de somar.", "evidence": "round(a)+round(b)", "customer_impact": "1 centavo",
             "counterpoint": {"argument": "recalcula depois", "why_it_fails": "só na exibição"}, "comment_id": 5501},
            {"key": "C2", "kind": "inline", "path": "src/split.py", "line": 10, "severity": "AJUSTA",
             "timing": "oportunidade", "origin": "introduzido", "source": "excesso", "title": "Abstração sobrando",
             "body": "Essa factory tem um único uso.", "comment_id": 5502},
            {"key": "G1", "kind": "general", "severity": "AJUSTA", "timing": "proxima_parte", "origin": "introduzido",
             "source": "testes", "title": "Estorno sem teste", "body": "Falta teste do estorno em RefundService.",
             "comment_id": 9001},
            {"key": "R1", "kind": "report_only", "path": "src/old.py", "line": 3, "severity": "AJUSTA",
             "timing": "debito_tecnico", "origin": "pre_existente", "source": "arquitetura", "title": "Legado"},
        ],
    }
    base.update(over)
    return base
