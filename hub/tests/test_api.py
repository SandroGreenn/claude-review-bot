from datetime import date

from reviewhub import context_sync, db, insights
from reviewhub.collector import update_memory
from reviewhub.fixtures import seed

from conftest import BEARER, USER, payload


def test_ingest_auth_validation_and_idempotency(client, conn):
    assert client.post("/v1/runs", json=payload()).status_code == 401
    assert client.post("/v1/runs", json=payload(), headers={"Authorization": "Bearer x"}).status_code == 401

    bad = payload()
    bad["findings"][0]["timing"] = "agora"
    assert client.post("/v1/runs", json=bad, headers=BEARER).status_code == 422
    assert client.post("/v1/runs", json=payload(status="skipped", skip_reason="porque sim", findings=[]),
                       headers=BEARER).status_code == 422

    r1 = client.post("/v1/runs", json=payload(), headers=BEARER)
    assert r1.status_code == 201 and r1.json()["findings"] == 4
    p2 = payload(summary="Atualizado")
    p2["findings"] = p2["findings"][:2]
    r2 = client.post("/v1/runs", json=p2, headers=BEARER)
    assert r2.json()["run_id"] == r1.json()["run_id"]
    assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 1
    assert conn.execute("SELECT summary FROM runs").fetchone()[0] == "Atualizado"
    assert conn.execute("SELECT COUNT(*) FROM findings").fetchone()[0] == 2
    url = conn.execute("SELECT comment_url FROM findings WHERE key = 'C1'").fetchone()[0]
    assert url == "https://github.com/minha-org/greenn-back/pull/42#discussion_r5501"

    failed = payload(run_key="minha-org/greenn-back#124#1", status="failed", findings=[], summary=None,
                     delivery=None, review_id=None, review_url=None, event=None)
    assert client.post("/v1/runs", json=failed, headers=BEARER).status_code == 201
    skipped = payload(run_key="minha-org/gateway#9#1", repo="minha-org/gateway", team="checkout",
                      status="skipped", skip_reason="diff_grande", findings=[], metrics={},
                      tier=None, model=None, effort=None, summary=None, delivery=None)
    assert client.post("/v1/runs", json=skipped, headers=BEARER).status_code == 201


def test_preflight_budget(client, conn):
    client.post("/v1/runs", json=payload(metrics={"cost_usd": 12.0}), headers=BEARER)
    ok = client.get("/v1/preflight?repo=minha-org/greenn-back&budget=2", headers=BEARER).json()
    assert ok == {"allowed": True, "reason": None, "spent_today_usd": 12.0, "budget_usd": 15.0}
    over = client.get("/v1/preflight?team=techfin&budget=5", headers=BEARER).json()
    assert over["allowed"] is False and over["reason"] == "orcamento"
    # time sem orçamento próprio usa limits.daily_budget_usd
    assert client.get("/v1/preflight?team=checkout&budget=1", headers=BEARER).json()["budget_usd"] == 20.0
    assert client.get("/v1/preflight?team=techfin").status_code == 401


def test_memory_endpoints(client, conn):
    client.post("/v1/runs", json=payload(), headers=BEARER)
    conn.execute("UPDATE findings SET reply_verdict = 'contested', reply_reason = 'É exigência do adquirente', "
                 "reply_text = 'não, é exigência' WHERE key = 'C1'")
    conn.execute("UPDATE findings SET thumbs_down = 1 WHERE key = 'C2'")
    update_memory(conn)
    got = client.get("/v1/memory?repo=minha-org/greenn-back&paths=src/split.py", headers=BEARER).json()["memories"]
    assert [m["path"] for m in got] == ["src/split.py", "src/fee.py"]
    assert got[1]["reason"] == "É exigência do adquirente"
    assert got[0]["reason"] == "Marcado com 👎, sem resposta"
    many = ",".join(f"src/f{i}.py" for i in range(80))
    assert client.get(f"/v1/memory?repo=minha-org/greenn-back&paths={many}", headers=BEARER).status_code == 200
    panel = client.get("/api/memory?repo=minha-org/greenn-back", headers=USER).json()["memories"]
    assert len(panel) == 2 and {m["count"] for m in panel} == {1}

    # aceito depois: sai da memória
    conn.execute("UPDATE findings SET reply_verdict = 'accepted' WHERE key = 'C1'")
    update_memory(conn)
    assert len(client.get("/v1/memory?repo=minha-org/greenn-back", headers=BEARER).json()["memories"]) == 1


def test_panel_requires_user_and_serves_static_with_csp(client):
    assert client.get("/api/overview").status_code == 401
    r = client.get("/")
    assert r.status_code == 200 and "painel" in r.text
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert client.get("/healthz").json() == {"ok": True}
    assert client.get("/api/meta", headers=USER).json()["user"] == "techlead"


def test_panel_routes_with_seeded_data(client, conn):
    seed(conn)
    meta = client.get("/api/meta", headers=USER).json()
    assert {t["id"] for t in meta["teams"]} == {"techfin", "checkout", "plataforma"}
    assert {"name": "minha-org/greenn-back", "team": "techfin", "base_branches": ["main"]} in meta["repos"]
    assert {"name": "minha-org/gateway", "team": "checkout", "base_branches": ["staging"]} in meta["repos"]
    assert meta["context_repo_url"] == "https://github.com/minha-org/review-context"

    ov = client.get("/api/overview", headers=USER).json()
    assert set(ov["runs"]) == {"posted", "skipped", "failed"} and ov["runs"]["posted"] > 0
    q = ov["quality"]
    assert q["judged"] == q["useful"] + q["rejected"] + q["ignored"]
    assert {t["key"] for t in ov["by_team"]} <= {"techfin", "checkout", "plataforma"}
    assert all("budget_usd" in t and "runs" in t for t in ov["by_team"])
    techfin = client.get("/api/overview?team=techfin", headers=USER).json()
    assert [t["key"] for t in techfin["by_team"]] == ["techfin"]

    qual = client.get("/api/quality?start=2000-01-01", headers=USER).json()
    for key in ("by_week", "by_source", "by_severity", "by_timing", "by_rule", "by_model", "by_team", "by_repo"):
        assert qual[key], key
    weeks = [w["week"] for w in qual["by_week"]]
    assert weeks == sorted(weeks) and all(date.fromisoformat(w).weekday() == 0 for w in weeks)
    assert {g["key"] for g in qual["by_timing"]} <= {"corrigir_agora", "proxima_parte", "oportunidade", "debito_tecnico"}
    labels = {g["key"]: g["label"] for g in qual["by_source"]}
    assert labels.get("excesso") == "Excesso de engenharia"
    rising = qual["attention"]["rising"]
    assert any(a["key"] == "excesso" and a["rate_now"] - a["rate_before"] >= 0.2 for a in rising), rising
    assert all(not r["dev"].endswith("[bot]") for r in qual["attention"]["repeats"])

    use = client.get("/api/usage", headers=USER).json()
    assert len(use["daily"]) == 30 and use["by_model"] and use["by_tier"] and use["skips"]
    assert any(d["billed_usd"] for d in use["daily"])
    assert all(d["billed_usd"] is None for d in client.get("/api/usage?team=techfin", headers=USER).json()["daily"])

    rules = client.get("/api/rules?start=2000-01-01", headers=USER).json()
    assert rules["new_rule_url"] == "https://github.com/minha-org/review-context/new/main/plugins/org-review/rules"
    ids = {r["id"] for r in rules["rules"]}
    assert "techfin/dominio-sem-justificativa" in ids and "global/dinheiro-float" in ids
    r0 = next(r for r in rules["rules"] if r["id"] == "global/dinheiro-float")
    assert r0["url"].endswith("/blob/main/plugins/org-review/rules/global/dinheiro-float.md")
    only_techfin = {r["scope"] for r in client.get("/api/rules?team=techfin", headers=USER).json()["rules"]}
    assert only_techfin == {"global", "techfin"}

    runs = client.get("/api/runs?limit=10", headers=USER).json()["runs"]
    assert len(runs) == 10
    posted = client.get("/api/runs?status=posted&limit=5", headers=USER).json()["runs"]
    detail = client.get(f"/api/runs/{posted[0]['id']}", headers=USER).json()
    assert detail["delivery"]["verdict"] in ("entrega", "parcial", "sem_tarefa")
    for f in detail["findings"]:
        assert f["outcome"] in ("useful", "rejected", "ignored", "pending", "not_posted")
    assert client.get("/api/runs/999999", headers=USER).status_code == 404


def test_context_sync_from_git_repo(tmp_path, db_file):
    import subprocess

    from reviewhub.fixtures import write_context

    origin = write_context(tmp_path / "origin")
    for cmd in (["init", "-q", "-b", "main"], ["add", "-A"],
                ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "init"]):
        subprocess.run(["git", "-C", str(origin), *cmd], check=True)
    c = db.connect(db_file)
    db.init(c)
    target = tmp_path / "checkout"
    res = context_sync.sync(c, target, repo_url=str(origin), token=None)
    assert res == {"teams": 3, "repos": 5, "rules": 5}
    rule = c.execute("SELECT * FROM context_rules WHERE id = 'techfin/dominio-sem-justificativa'").fetchone()
    assert rule["scope"] == "techfin" and rule["severity"] == "BLOQUEIA"
    assert rule["repos"] == '["greenn-back"]' and rule["paths"] == '["src/domain/*"]'

    # regra nova no repo de origem chega na próxima sincronização (pull)
    new = origin / "plugins/org-review/rules/global/nova.md"
    new.write_text("---\ntitle: Nova\nseverity: AJUSTA   # comentário\nactive: false\n---\ntexto\n")
    subprocess.run(["git", "-C", str(origin), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(origin), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "n"],
                   check=True)
    assert context_sync.sync(c, target, repo_url=str(origin), token=None)["rules"] == 6
    nova = c.execute("SELECT severity, active FROM context_rules WHERE id = 'global/nova'").fetchone()
    assert tuple(nova) == ("AJUSTA", 0)
    assert context_sync.web_url("https://x-access-token:abc@github.com/o/r.git") == "https://github.com/o/r"


def test_period_bounds():
    assert insights.period_bounds(None, "2026-11-30") == ("2026-11-01", "2026-11-30")
    assert insights.period_bounds("2026-12-01", "2026-11-01") == ("2026-11-01", "2026-12-01")
