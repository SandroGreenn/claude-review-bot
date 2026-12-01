from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import httpx

from reviewhub import collector, db, signals
from reviewhub.classifier import HaikuClassifier
from reviewhub.github import GitHub

from conftest import BEARER, payload

REPO = "minha-org/greenn-back"
OLD, NEW = "a" * 40, "b" * 40
MARK = "<!-- org-review run={run} id={id} sev={sev} tim={tim} src={src} rule={rule} team=techfin -->"

PATCH_FEE = "@@ -40,5 +40,5 @@ def total():\n ctx\n ctx\n-    return round(a) + round(b)\n+    return round(a + b)\n ctx\n ctx\n"


def fake_github(state="closed", merged=True, pulls_for_discover=None):
    backfill_run = f"{REPO}#555#1"
    comments = [
        {"id": 5501, "path": "src/fee.py", "line": 42, "body": "Arredonda antes.\n" + MARK.format(
            run=f"{REPO}#123#1", id="C1", sev="BLOQUEIA", tim="corrigir_agora", src="negocio", rule="global/dinheiro-float"),
         "user": {"login": "github-actions[bot]", "type": "Bot"}, "reactions": {"+1": 0, "-1": 0},
         "created_at": "2026-11-20T10:00:00Z"},
        {"id": 5502, "path": "src/split.py", "line": 10, "body": "Factory com um uso.\n" + MARK.format(
            run=f"{REPO}#123#1", id="C2", sev="AJUSTA", tim="oportunidade", src="excesso", rule="-"),
         "user": {"login": "github-actions[bot]", "type": "Bot"}, "reactions": {"+1": 0, "-1": 1},
         "created_at": "2026-11-20T10:00:00Z"},
        {"id": 5600, "in_reply_to_id": 5502, "body": "É intencional, vamos ter mais implementações no próximo sprint",
         "user": {"login": "ana-dev", "type": "User"}, "created_at": "2026-11-20T11:00:00Z"},
        # comentário de um review que o hub não recebeu (hub fora do ar)
        {"id": 7001, "path": "src/x.py", "line": 5, "original_commit_id": "c" * 40,
         "pull_request_review_id": 8001, "html_url": "https://github.com/x#discussion_r7001",
         "body": "Pode dar null aqui. Vale um guard.\n" + MARK.format(
             run=backfill_run, id="C1", sev="AJUSTA", tim="oportunidade", src="negocio", rule="-"),
         "user": {"login": "github-actions[bot]", "type": "Bot"}, "reactions": {"+1": 1, "-1": 0},
         "created_at": "2026-11-21T10:00:00Z"},
    ]
    reviews = [
        {"id": 8001, "commit_id": "c" * 40, "html_url": "https://github.com/x#pullrequestreview-8001",
         "submitted_at": "2026-11-21T10:00:00Z",
         "body": f"<!-- org-review run={backfill_run} head={'d' * 40} -->\n## Review\n\nFalta teste do estorno.\n"
                 + MARK.format(run=backfill_run, id="G1", sev="AJUSTA", tim="proxima_parte", src="testes", rule="-")
                 + "\n\n`src/y.py:7` Linha fora do diff: vale um guard.\n"
                 + MARK.format(run=backfill_run, id="G2", sev="AJUSTA", tim="oportunidade", src="negocio", rule="-")},
    ]
    pull = {"number": 42, "title": "Ajusta taxa", "user": {"login": "ana-dev"}, "base": {"ref": "main"},
            "state": state, "merged_at": "2026-11-25T10:00:00Z" if merged else None,
            "closed_at": "2026-11-25T10:00:00Z" if state == "closed" else None, "head": {"sha": NEW},
            "updated_at": "2026-11-25T10:00:00Z"}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == f"/repos/{REPO}/pulls/42":
            return httpx.Response(200, json=pull)
        if path == f"/repos/{REPO}/pulls/42/comments":
            return httpx.Response(200, json=comments)
        if path == f"/repos/{REPO}/pulls/42/reviews":
            return httpx.Response(200, json=reviews)
        if path == f"/repos/{REPO}/compare/{OLD}...{NEW}":
            return httpx.Response(200, json={"files": [
                {"filename": "src/fee.py", "patch": PATCH_FEE},
                {"filename": "tests/RefundServiceTest.php", "patch": "@@ -0,0 +1,3 @@\n+a\n+b\n+c\n"},
            ]})
        if path.startswith(f"/repos/{REPO}/compare/"):
            return httpx.Response(404, json={"message": "No common ancestor"})
        if path.endswith("/pulls") and request.url.params.get("state") == "all":
            items = (pulls_for_discover or []) if path == f"/repos/{REPO}/pulls" else []
            return httpx.Response(200, json=items)
        if path == "/graphql":
            nodes = [{"isResolved": True, "comments": {"nodes": [{"databaseId": 5501}]}},
                     {"isResolved": False, "comments": {"nodes": [{"databaseId": 5502}]}}]
            return httpx.Response(200, json={"data": {"repository": {"pullRequest": {"reviewThreads": {
                "pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": nodes}}}}})
        return httpx.Response(404, json={"message": f"unexpected {path}"})

    return GitHub("x", transport=httpx.MockTransport(handler))


class FakeClassifier:
    def __init__(self):
        self.calls = []

    def classify(self, items):
        self.calls.append(items)
        return {it["id"]: ("contested", "Abstração planejada para o próximo sprint") for it in items}


def ingest(client, **over):
    p = payload(**over)
    p["findings"][2]["body"] = "Falta teste do estorno em RefundServiceTest."
    r = client.post("/v1/runs", json=p, headers=BEARER)
    assert r.status_code == 201, r.text


def outcomes(conn):
    return {(r["run_key"], r["key"]): r["outcome"] for r in db.rows(conn, """
        SELECT r.run_key, o.key, o.outcome FROM v_finding_outcome o JOIN runs r ON r.id = o.run_id""")}


def test_signals_outcomes_memory_and_backfill(client, conn):
    ingest(client)
    clf = FakeClassifier()
    stats = collector.run_once(conn, fake_github(pulls_for_discover=[{"number": 42, "updated_at": "2099-01-01T00:00:00Z"}]),
                               clf, sync_context=False)
    assert stats["errors"] == 0 and stats["classified"] == 1

    got = outcomes(conn)
    run = f"{REPO}#123#1"
    assert got[(run, "C1")] == "useful"        # código mudou a ±3 linhas
    assert got[(run, "C2")] == "rejected"      # resposta contestada + 👎
    assert got[(run, "G1")] == "useful"        # arquivo citado mudou
    assert got[(run, "R1")] == "not_posted"
    # backfill: run e findings reconstruídos dos marcadores
    assert got[(f"{REPO}#555#1", "C1")] == "useful"   # 👍
    assert got[(f"{REPO}#555#1", "G1")] == "ignored"  # PR fechado sem sinal
    back = conn.execute("SELECT * FROM runs WHERE run_key = ?", (f"{REPO}#555#1",)).fetchone()
    assert back["backfilled"] == 1 and back["team"] == "techfin" and back["pr_author"] == "ana-dev"
    g1 = conn.execute("SELECT body, source, timing FROM findings WHERE run_id = ? AND key = 'G1'", (back["id"],)).fetchone()
    assert tuple(g1) == ("Falta teste do estorno.", "testes", "proxima_parte")
    assert back["head_sha"] == "d" * 40  # head do marcador de cabeçalho, não o commit do review
    g2 = conn.execute("SELECT kind, path, line FROM findings WHERE run_id = ? AND key = 'G2'", (back["id"],)).fetchone()
    assert tuple(g2) == ("general", "src/y.py", 7)
    assert conn.execute("SELECT COUNT(*) FROM findings WHERE run_id = ?", (back["id"],)).fetchone()[0] == 3

    c1 = conn.execute("SELECT resolved, final FROM findings WHERE comment_id = 5501").fetchone()
    assert tuple(c1) == (1, 1)
    assert conn.execute("SELECT state FROM pull_requests WHERE pr_number = 42").fetchone()[0] == "merged"

    mem = db.rows(conn, "SELECT repo, source, reason FROM dismissal_memory")
    assert mem == [{"repo": REPO, "source": "excesso", "reason": "Abstração planejada para o próximo sprint"}]

    # segunda rodada: nada novo para classificar (texto já classificado) e PR final não é revisitado
    clf2 = FakeClassifier()
    collector.run_once(conn, fake_github(), clf2, sync_context=False)
    assert clf2.calls == []


def test_general_item_from_out_of_diff_inline_gets_code_changed(client, conn):
    p = payload()
    # inline cuja linha ficou fora do diff: vira geral, com prefixo `path:linha` e path/line mantidos
    p["findings"] = [{"key": "G1", "kind": "general", "path": "src/fee.py", "line": 41, "severity": "AJUSTA",
                      "timing": "oportunidade", "origin": "introduzido", "source": "negocio", "title": "Guard",
                      "body": "`src/fee.py:41` Vale um guard.", "comment_id": 9001}]
    assert client.post("/v1/runs", json=p, headers=BEARER).status_code == 201
    collector.collect_pr(conn, fake_github(), REPO, 42)
    assert outcomes(conn)[(f"{REPO}#123#1", "G1")] == "useful"


def test_open_pr_stays_pending_until_21_days(client, conn):
    ingest(client, head_sha=NEW)  # nada mudou desde o review
    gh = fake_github(state="open", merged=False)
    collector.collect_pr(conn, gh, REPO, 42)
    assert outcomes(conn)[(f"{REPO}#123#1", "C1")] == "pending"
    later = datetime.now(timezone.utc) + timedelta(days=22)
    collector.collect_pr(conn, gh, REPO, 42, now=later)
    assert outcomes(conn)[(f"{REPO}#123#1", "C1")] == "ignored"


def test_ingest_after_backfill_keeps_signals(client, conn):
    collector.collect_pr(conn, fake_github(), REPO, 42)
    before = conn.execute("SELECT thumbs_up FROM findings WHERE comment_id = 7001").fetchone()[0]
    assert before == 1
    # a ingestão atrasada do mesmo run chega depois: substitui o conteúdo, mantém os sinais
    late = payload(run_key=f"{REPO}#555#1", findings=[
        {"key": "C1", "kind": "inline", "path": "src/x.py", "line": 5, "severity": "AJUSTA", "timing": "oportunidade",
         "origin": "introduzido", "source": "negocio", "title": "Null sem guard", "body": "Pode dar null aqui.",
         "comment_id": 7001}])
    assert client.post("/v1/runs", json=late, headers=BEARER).status_code == 201
    row = conn.execute("SELECT f.title, f.thumbs_up, f.backfilled, r.backfilled AS rb, r.cost_usd FROM findings f "
                       "JOIN runs r ON r.id = f.run_id WHERE f.comment_id = 7001").fetchone()
    assert tuple(row) == ("Null sem guard", 1, 0, 0, 0.8)


def test_changed_near_and_markers():
    assert signals.changed_near(PATCH_FEE, 42)
    assert not signals.changed_near(PATCH_FEE, 50)
    assert signals.changed_old_lines("@@ -10,2 +10,3 @@\n a\n+b\n c\n") == [11]
    assert signals.parse_markers("<!-- org-review run=o/r#1#1 head=abc -->") == []
    assert signals.head_markers("<!-- org-review run=o/r#1#1 head=abc -->") == {"o/r#1#1": "abc"}
    assert signals.path_prefix("`app/A.php:12` texto") == ("app/A.php", 12)
    assert signals.path_prefix("sem prefixo") == (None, None)
    m = signals.parse_markers("x " + MARK.format(run="o/r#1#2", id="G3", sev="AJUSTA", tim="oportunidade",
                                                  src="testes", rule="-"))
    assert m[0]["run"] == "o/r#1#2" and m[0]["id"] == "G3" and m[0]["rule"] is None and m[0]["team"] == "techfin"
    assert signals.mentioned_files_changed(["app/RefundService.php"], "falta teste no RefundService")
    assert not signals.mentioned_files_changed(["app/a.php"], "qualquer coisa")


def test_haiku_classifier_parses_and_handles_refusal():
    from reviewhub.classifier import Classification, Classified

    class Messages:
        def __init__(self, response):
            self.response, self.kwargs = response, None

        def parse(self, **kwargs):
            self.kwargs = kwargs
            return self.response

    ok = NS(stop_reason="end_turn", parsed_output=Classification(items=[
        Classified(id=1, verdict="accepted", reason="corrigiu"), Classified(id=99, verdict="neutral", reason="x")]))
    msgs = Messages(ok)
    clf = HaikuClassifier(client=NS(messages=msgs))
    assert clf.classify([{"id": 1, "body": "b", "reply": "valeu, corrigido"}]) == {1: ("accepted", "corrigiu")}
    assert msgs.kwargs["model"] == "claude-haiku-5-5" and msgs.kwargs["output_format"] is Classification
    assert "<item id=\"1\">" in msgs.kwargs["messages"][0]["content"]

    refused = HaikuClassifier(client=NS(messages=Messages(NS(stop_reason="refusal", parsed_output=None))))
    assert refused.classify([{"id": 1, "body": "b", "reply": "r"}]) == {}
    assert HaikuClassifier(client=None).classify([{"id": 1, "body": "b", "reply": "r"}]) == {}


def test_sync_anthropic_cost(conn):
    item = NS(starting_at=datetime(2026, 11, 30, tzinfo=timezone.utc), group=NS(model="claude-opus-5-5"),
              cost=NS(amount="1234.5", list_amount="1300", requests=17))
    calls = {}

    class Cost:
        def list(self, **kw):
            calls.update(kw)
            return [item]

    fake = NS(beta=NS(organization=NS(analytics=NS(cost=Cost()))))
    assert collector.sync_anthropic_cost(conn, fake, "wrkspc_1") == 1
    assert calls["workspace_ids"] == ["wrkspc_1"] and calls["group_by"] == ["model"]
    assert tuple(conn.execute("SELECT day, amount_usd, requests FROM anthropic_daily_cost").fetchone()) == \
        ("2026-11-30", 12.345, 17)
