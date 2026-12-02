"""Aba Devs: o que mais volta nos reviews e para quem (autor do PR)."""

from conftest import BEARER, USER, payload


def _ingest(client, n, author, pr):
    p = payload(run_key=f"minha-org/greenn-back#{n}#1", pr_number=pr, pr_author=author)
    assert client.post("/v1/runs", json=p, headers=BEARER).status_code == 201


def test_frequencia_por_tipo_e_por_dev(client, conn):
    _ingest(client, 1, "ana-dev", 42)
    _ingest(client, 2, "ana-dev", 42)  # re-review do mesmo PR: 1 PR, apontamentos somam
    _ingest(client, 3, "ana-dev", 43)
    _ingest(client, 4, "bruno-dev", 50)
    _ingest(client, 5, "dependabot[bot]", 60)  # bot não entra
    # o bot errou no "excesso" do bruno: contestado não conta como procedente
    conn.execute("""UPDATE findings SET reply_verdict = 'contested' WHERE source = 'excesso'
                    AND run_id = (SELECT id FROM runs WHERE pr_author = 'bruno-dev')""")

    data = client.get("/api/devs", headers=USER).json()
    devs = {d["dev"]: d for d in data["devs"]}
    assert set(devs) == {"ana-dev", "bruno-dev"}
    ana, bruno = devs["ana-dev"], devs["bruno-dev"]
    # 3 publicados por execução (C1, C2, G1); o R1 pré-existente não é do dev
    assert (ana["prs"], ana["findings"], ana["valid"], ana["blocking"]) == (2, 9, 9, 3)
    assert ana["per_pr"] == 4.5
    assert ana["types"] == {"rule:dinheiro-float": 3, "source:excesso": 3, "source:testes": 3}
    assert (bruno["findings"], bruno["valid"], bruno["rejected"]) == (3, 2, 1)
    assert "source:excesso" not in bruno["types"]

    types = {t["key"]: t for t in data["types"]}
    assert types["rule:dinheiro-float"]["label"] == "Valor monetário em float"  # título da regra
    assert types["rule:dinheiro-float"]["valid"] == 4 and types["rule:dinheiro-float"]["devs"] == 2
    assert types["source:excesso"]["valid"] == 3 and types["source:excesso"]["rejected"] == 1
    assert data["types"][0]["valid"] >= data["types"][-1]["valid"]
    assert data["org"] == {"prs": 3, "valid": 11, "per_pr": 3.67}


def test_visao_individual(client, conn):
    _ingest(client, 1, "ana-dev", 42)
    _ingest(client, 2, "bruno-dev", 50)
    conn.execute("UPDATE findings SET code_changed = 1 WHERE key = 'C1'")

    ana = client.get("/api/devs/ana-dev", headers=USER).json()
    assert (ana["dev"], ana["prs"], ana["valid"], ana["per_pr"], ana["org_per_pr"]) == ("ana-dev", 1, 3, 3.0, 3.0)
    t = {x["key"]: x for x in ana["types"]}["rule:dinheiro-float"]
    assert (t["valid"], t["per_pr"], t["org_per_pr"], t["vs_org"], t["useful"]) == (1, 1.0, 1.0, 1.0, 1)
    assert len(ana["items"]) == 3 and {i["type_label"] for i in ana["items"]} >= {"Valor monetário em float"}
    assert all(i["repo"] == "minha-org/greenn-back" and i["pr_number"] == 42 for i in ana["items"])
    assert ana["by_week"] and ana["quality"]["useful"] == 1  # só os apontamentos dos PRs da ana

    vazio = client.get("/api/devs/ninguem", headers=USER).json()
    assert (vazio["prs"], vazio["valid"], vazio["items"], vazio["per_pr"]) == (0, 0, [], None)
    assert client.get("/api/devs").status_code == 401
