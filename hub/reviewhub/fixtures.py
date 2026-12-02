"""Banco de exemplo e respostas JSON de cada rota do painel (para desenvolver o front sem dados reais).

Uso:
  python -m reviewhub.fixtures hub/web-fixtures
"""

from __future__ import annotations

import json
import random
import sqlite3
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

from . import context_sync, db
from .collector import update_memory

CONFIG = """
org = "minha-org"
bot_login = "github-actions[bot]"

[defaults]
base_branches = ["staging"]
trigger = "auto"

[limits]
daily_budget_usd = 20.0

[[tiers]]
name = "small"
model = "claude-sonnet-5-5"
effort = "medium"
max_budget_usd = 1.5
max_lines = 150
max_files = 5

[[tiers]]
name = "large"
model = "claude-opus-5-5"
effort = "medium"
max_budget_usd = 5.0

[[teams]]
id = "techfin"
name = "TechFin"
daily_budget_usd = 15.0

[[teams]]
id = "checkout"
name = "Checkout"

[[teams]]
id = "plataforma"
name = "Plataforma"
daily_budget_usd = 10.0

[[repos]]
name = "minha-org/greenn-back"
team = "techfin"
base_branches = ["main"]

[[repos]]
name = "minha-org/greenn-adm"
team = "techfin"
base_branches = ["main"]

[[repos]]
name = "minha-org/gateway"
team = "checkout"
pci = true

[[repos]]
name = "minha-org/new-checkout"
team = "checkout"
pci = true

[[repos]]
name = "minha-org/infra-tools"
team = "plataforma"
"""

RULES = {
    "dinheiro-float.md": ("Valor monetário em float", "BLOQUEIA", "", "src/*"),
    "log-dado-sensivel.md": ("Dado sensível em log", "BLOQUEIA", "", ""),
    "dominio-sem-justificativa.md": ("Pasta em Domain que não é domínio", "BLOQUEIA", "greenn-back", "src/domain/*"),
    "idempotencia-gateway.md": ("Chamada ao gateway sem idempotency key", "BLOQUEIA", "gateway, new-checkout", ""),
    "terraform-sem-tag.md": ("Recurso Terraform sem tags de custo", "AJUSTA", "", "*.tf"),
}

SOURCES = ["negocio", "seguranca", "arquitetura", "acoplamento", "excesso", "testes", "engdocs", "regras"]
TIMINGS = ["corrigir_agora", "proxima_parte", "oportunidade", "debito_tecnico"]
DEVS = ["dev-ana", "dev-bruno", "dev-carla", "dev-diego", "dev-junior", "dependabot[bot]"]
# Cada dev tem um padrão do que mais volta nos PRs dele (para a aba Devs mostrar diferenças reais entre pessoas).
DEV_FOCUS = {
    "dev-ana": [("testes", None), ("testes", None), ("acoplamento", None)],
    "dev-bruno": [("regras", "dinheiro-float"), ("negocio", None), ("regras", "dinheiro-float")],
    "dev-carla": [("excesso", None), ("excesso", None), ("arquitetura", None)],
    "dev-diego": [("seguranca", None), ("regras", "log-dado-sensivel"), ("seguranca", None)],
    "dev-junior": [("arquitetura", None), ("testes", None), ("negocio", None), ("regras", "dinheiro-float")],
}
TITLES = {
    "negocio": ["Arredondamento por parcela antes da soma", "Estorno parcial maior que o saldo", "Status do pedido não volta no erro"],
    "seguranca": ["Endpoint sem checagem de dono do recurso", "Token do gateway exposto na resposta", "SQL montado com input do usuário"],
    "arquitetura": ["Regra de negócio no controller", "Acesso ao banco fora do repositório", "Service chamando outro domínio direto"],
    "acoplamento": ["Módulo importa detalhe interno de outro", "Mudança obriga deploy junto de outro serviço"],
    "excesso": ["Interface com uma implementação só", "Factory para um único caso", "Camada nova sem uso fora do PR"],
    "testes": ["Faltou teste do caso de borda", "Teste não cobre o caminho de erro", "Mudança de regra sem teste"],
    "engdocs": ["Contrato de evento diverge do eng-docs", "Nova tabela fora do mapa de domínios"],
}
REPLIES = {
    "accepted": ("Boa, corrigido no próximo commit", "Dev concordou e corrigiu"),
    "contested": ("Isso é intencional, o adquirente exige arredondar por parcela", "Arredondamento exigido pelo adquirente"),
    "neutral": ("Pode detalhar melhor?", "Pediu mais detalhe"),
}


def write_context(root: Path) -> Path:
    plugin = root / "plugins" / "org-review"
    (plugin / "rules").mkdir(parents=True, exist_ok=True)
    (plugin / "config.toml").write_text(CONFIG, encoding="utf-8")
    for name, (title, severity, repos, paths) in RULES.items():
        (plugin / "rules" / name).write_text(
            f"---\ntitle: {title}\nseverity: {severity}\nrepos: {repos}\npaths: {paths}\n---\nTexto da regra {title}.\n",
            encoding="utf-8")
    (plugin / "rules" / "README.md").write_text("Como escrever regras.\n", encoding="utf-8")
    return root


def seed(conn: sqlite3.Connection, today: date | None = None, weeks: int = 9, seed_value: int = 7) -> None:
    """Popula ~9 semanas de execuções de 3 times, com desfechos variados e uma regra que piora."""
    today = today or date.today()
    rnd = random.Random(seed_value)
    repos = [(r["name"], r["team"]) for r in conn.execute("SELECT name, team FROM context_repos")]
    rule_titles = {r["id"]: r["title"] for r in conn.execute("SELECT id, title FROM context_rules")}
    rules_by_repo = {}
    for name, _ in repos:
        short = name.split("/")[-1]
        rules_by_repo[name] = [r["id"] for r in conn.execute("SELECT id, repos FROM context_rules")
                               if not json.loads(r["repos"]) or short in json.loads(r["repos"])]
    run_n = 0
    with db.tx(conn):
        for day_offset in range(weeks * 7 - 1, -1, -1):
            day = today - timedelta(days=day_offset)
            if day.weekday() >= 5:
                continue
            for _ in range(rnd.randint(3, 7)):
                run_n += 1
                repo, team = rnd.choice(repos)
                status = rnd.choices(["posted", "skipped", "failed"], [0.8, 0.15, 0.05])[0]
                skip = rnd.choice(["ja_revisado", "sem_codigo_de_producao", "nada_novo", "diff_grande",
                                   "base_fora_do_escopo"]) if status == "skipped" else None
                tier, model = rnd.choice([("small", "claude-sonnet-5-5"), ("medium", "claude-sonnet-5-5"),
                                          ("large", "claude-opus-5-5")])
                cost = None if status == "skipped" else round(rnd.uniform(0.2, 3.5), 4)
                created = datetime.combine(day, datetime.min.time()) + timedelta(hours=rnd.randint(9, 18))
                pr = 1000 + run_n
                author = rnd.choice(DEVS)
                run_id = conn.execute(
                    """
                    INSERT INTO runs (run_key, repo, pr_number, pr_title, pr_author, base_ref, head_sha, team, trigger,
                        mode, status, skip_reason, tier, model, effort, lines_changed, files_changed, cost_usd,
                        duration_ms, num_turns, input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens,
                        review_id, review_url, event, summary, delivery_verdict, delivery_reason, clickup_task, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'auto', ?, ?, ?, ?, ?, 'medium', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                            'COMMENT', ?, ?, ?, ?, ?)
                    RETURNING id
                    """,
                    (f"{repo}#{900000 + run_n}#1", repo, pr, f"Ajuste #{run_n} no fluxo de {team}", author,
                     "main" if team == "techfin" else "staging", f"{run_n:040x}", team,
                     rnd.choice(["full", "full", "incremental"]), status, skip,
                     None if status == "skipped" else tier, None if status == "skipped" else model,
                     rnd.randint(20, 900), rnd.randint(1, 20), cost,
                     None if cost is None else rnd.randint(90_000, 900_000), None if cost is None else rnd.randint(8, 40),
                     None if cost is None else rnd.randint(500, 5000), None if cost is None else rnd.randint(2000, 20000),
                     None if cost is None else rnd.randint(100_000, 900_000), None if cost is None else rnd.randint(5000, 80000),
                     None if status != "posted" else 700000 + run_n,
                     None if status != "posted" else f"https://github.com/{repo}/pull/{pr}#pullrequestreview-{700000 + run_n}",
                     None if status != "posted" else "Mudança no cálculo de repasse; risco médio.",
                     None if status != "posted" else rnd.choice(["entrega", "parcial", "sem_tarefa"]),
                     None if status != "posted" else "Comparado com a tarefa do ClickUp.",
                     None if status != "posted" else f"86a{run_n:05d}",
                     created.strftime("%Y-%m-%d %H:%M:%S")),
                ).fetchone()[0]
                if status != "posted":
                    continue
                age = (today - day).days
                focus = DEV_FOCUS.get(author, [])
                for i in range(rnd.randint(1 if author == "dev-junior" else 0, 5 if author == "dev-junior" else 4)):
                    source, focus_rule = rnd.choice(focus) if focus and rnd.random() < 0.55 else (rnd.choice(SOURCES), None)
                    if source != "excesso" and rnd.random() < 0.12:
                        source, focus_rule = "excesso", None  # volume para a piora de "excesso" ser visível
                    if source == "engdocs" and age < 28:
                        source = "arquitetura"  # "engdocs" some nas últimas 4 semanas -> attention.vanished
                    rule = (focus_rule or rnd.choice(rules_by_repo[repo])) if source == "regras" else None
                    # "excesso" piora nas últimas 4 semanas para aparecer em attention.rising
                    worse = source == "excesso" and age < 28
                    kind = rnd.choices(["inline", "general", "report_only"], [0.75, 0.15, 0.10])[0]
                    roll = rnd.random()
                    verdict = None
                    code_changed = 0
                    up = down = 0
                    if age > 2:
                        if roll < (0.15 if worse else 0.45):
                            code_changed = 1
                        elif roll < (0.75 if worse else 0.6):
                            verdict = "contested"
                        elif roll < 0.7:
                            verdict = "accepted"
                        elif roll < 0.75:
                            up = 1
                        elif roll < 0.8:
                            down = 1
                    final = int(age > 10)
                    severity = rnd.choice(["BLOQUEIA", "AJUSTA"])
                    timing = "corrigir_agora" if severity == "BLOQUEIA" else rnd.choice(TIMINGS[1:])
                    reply = REPLIES.get(verdict)
                    key = f"{'C' if kind == 'inline' else 'G'}{i + 1}"
                    comment_id = 5_000_000 + run_n * 10 + i if kind == "inline" else (700000 + run_n if kind == "general" else None)
                    conn.execute(
                        """
                        INSERT INTO findings (run_id, key, kind, path, line, severity, timing, origin, source, title, rule,
                            body, evidence, customer_impact, counter_argument, counter_why_fails, comment_id, comment_url,
                            code_changed, reply_author, reply_text, reply_verdict, reply_reason, reply_classified,
                            thumbs_up, thumbs_down, final)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (run_id, key, kind, f"src/{team}/Service{i}.php", 10 + i * 7, severity, timing,
                         "pre_existente" if kind == "report_only" else "introduzido", source,
                         rule_titles.get(rule) or rnd.choice(TITLES.get(source, [f"Achado {source}"])), rule, f"Comentário curto sobre {source}.",
                         "$total = round($a, 2) + round($b, 2);", "Seller recebe valor diferente do esperado",
                         "o total é recalculado depois", "só a exibição é recalculada",
                         comment_id,
                         f"https://github.com/{repo}/pull/{pr}#discussion_r{comment_id}" if kind == "inline" else None,
                         code_changed, author if reply else None, reply[0] if reply else None, verdict,
                         reply[1] if reply else None, reply[0] if reply else None, up, down, final),
                    )
        # dev que recebe o mesmo tipo de comentário 3 vezes em 14 dias -> attention.repeats
        for n in range(3):
            day = today - timedelta(days=2 + n * 3)
            run_id = conn.execute(
                "INSERT INTO runs (run_key, repo, pr_number, pr_title, pr_author, team, status, tier, model, cost_usd, "
                "created_at) VALUES (?, 'minha-org/greenn-back', ?, 'Endpoint novo', 'dev-bruno', 'techfin', 'posted', "
                "'small', 'claude-sonnet-5-5', 0.4, ?) RETURNING id",
                (f"minha-org/greenn-back#{800000 + n}#1", 5000 + n, f"{day.isoformat()} 15:00:00"),
            ).fetchone()[0]
            conn.execute(
                "INSERT INTO findings (run_id, key, kind, path, line, severity, timing, origin, source, title, body, "
                "comment_id) VALUES (?, 'C1', 'inline', 'src/Api/Controller.php', 20, 'AJUSTA', 'proxima_parte', "
                "'introduzido', 'testes', 'Endpoint novo sem teste', 'Falta teste do caminho de erro.', ?)",
                (run_id, 6_000_000 + n),
            )
    update_memory(conn)
    conn.execute("INSERT INTO anthropic_daily_cost (day, workspace_id, model, amount_usd) "
                 "SELECT date(created_at), 'wrkspc_demo', model, ROUND(SUM(cost_usd) * 1.02, 4) FROM runs "
                 "WHERE cost_usd IS NOT NULL AND date(created_at) < date('now', '-1 day') GROUP BY date(created_at), model "
                 "ON CONFLICT DO NOTHING")


def build(out_dir: Path) -> list[Path]:
    from fastapi.testclient import TestClient

    from .api import create_app

    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        ctx = write_context(tmp_path / "context")
        db_file = str(tmp_path / "demo.db")
        conn = db.connect(db_file)
        db.init(conn)
        context_sync.load(conn, ctx, "https://github.com/minha-org/review-context")
        seed(conn)
        first_run = conn.execute("SELECT id FROM runs WHERE status = 'posted' ORDER BY id DESC LIMIT 1").fetchone()[0]
        conn.close()
        client = TestClient(create_app(db_file=db_file, ingest_token="demo", web_dir=tmp_path / "noweb",
                                       sync_on_start=False))
        headers = {"X-Forwarded-User": "techlead-demo"}
        routes = {
            "meta": "/api/meta", "overview": "/api/overview", "overview-techfin": "/api/overview?team=techfin",
            "quality": "/api/quality", "usage": "/api/usage", "rules": "/api/rules",
            "runs": "/api/runs?limit=30", "run-detail": f"/api/runs/{first_run}", "memory": "/api/memory",
            "devs": "/api/devs", **{f"devs-{d}": f"/api/devs/{d}" for d in DEVS if not d.endswith("[bot]")},
        }
        written = []
        for name, url in routes.items():
            resp = client.get(url, headers=headers)
            resp.raise_for_status()
            path = out_dir / f"{name}.json"
            path.write_text(json.dumps(resp.json(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            written.append(path)
        return written


if __name__ == "__main__":
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "web-fixtures")
    for p in build(target):
        print(p)
