import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import FakeHttp, clean_env, lib

import publish  # noqa: E402

PATCH = "@@ -1,3 +1,5 @@\n linha1\n+nova2\n+nova3\n linha4\n-velha\n linha5\n@@ -20,2 +22,3 @@\n x\n+y\n z\n"
RUN_KEY = "minha-org/greenn-back#99#1"


def finding(**over):
    base = {"path": "src/fee.py", "line": 2, "start_line": None, "body": "Isso quebra, @fulano veja.",
            "severity": "BLOQUEIA", "timing": "corrigir_agora", "origin": "introduzido", "source": "negocio",
            "title": "Quebra o total", "rule": None, "evidence": "x = round(a)", "customer_impact": "centavo a menos",
            "counterpoint": {"argument": "recalcula depois", "why_it_fails": "só na tela"}}
    base.update(over)
    return base


def general(**over):
    item = finding(**over)
    for key in ("path", "line", "start_line"):
        item.pop(key)
    return item


def plan(**over):
    base = {"run": True, "skip_reason": None, "repo": "minha-org/greenn-back", "pr_number": 42,
            "pr_title": "Ajusta taxa", "pr_author": "dev", "base_ref": "main", "head_sha": "abc123",
            "previous_sha": None, "mode": "full", "trigger": "auto", "team": "techfin", "auto_approve": False,
            "bot_login": "github-actions[bot]", "tier": {"name": "small", "model": "claude-sonnet-5-5",
                                                         "effort": "medium", "max_budget_usd": 1.5},
            "review_mode": "rapida", "lines_changed": 20, "files_changed": 1, "max_inline_comments": 25,
            "ignore_globs": ["tests/*"], "clickup_task": None}
    base.update(over)
    return base


class DiffTest(unittest.TestCase):
    def test_linhas_comentaveis(self):
        lines = publish.commentable_lines(PATCH)
        self.assertEqual(sorted(lines), [1, 2, 3, 4, 5, 22, 23, 24])
        self.assertEqual((lines[5], lines[23]), (0, 1))


class PlaceTest(unittest.TestCase):
    diff = {"src/fee.py": publish.commentable_lines(PATCH)}

    def place(self, comments, generals=(), max_inline=25):
        out = {"comments": list(comments), "general": list(generals)}
        return publish.place_findings(out, self.diff, ["tests/*"], max_inline)

    def test_inline_na_linha(self):
        f = self.place([finding()])[0]
        self.assertEqual((f["kind"], f["key"], f["line"]), ("inline", "C1", 2))
        self.assertIn("@​fulano", f["body"])

    def test_linha_mais_proxima(self):
        f = self.place([finding(line=9, body="Problema. ```suggestion\nx\n```")])[0]
        self.assertEqual((f["kind"], f["line"]), ("inline", 5))
        self.assertTrue(f["body"].startswith("Sobre a linha 9:"))
        self.assertNotIn("suggestion", f["body"])

    def test_longe_do_diff_vira_geral(self):
        f = self.place([finding(line=60)])[0]
        self.assertEqual((f["kind"], f["key"], f["general_prefix"]), ("general", "G1", "`src/fee.py:60`"))

    def test_arquivo_fora_do_pr_vira_geral(self):
        self.assertEqual(self.place([finding(path="outro.py")])[0]["kind"], "general")

    def test_ignorado_e_pre_existente(self):
        placed = self.place([finding(path="tests/test_fee.py"), finding(origin="pre_existente")],
                            [general(origin="pre_existente")])
        self.assertEqual([f["kind"] for f in placed], ["dropped", "report_only", "report_only"])
        self.assertEqual([f["key"] for f in placed], ["D1", "R1", "R2"])

    def test_range_invalido_tira_suggestion(self):
        f = self.place([finding(line=22, start_line=5, body="Corrija. ```suggestion\ny\n```")])[0]
        self.assertIsNone(f["start_line"])
        self.assertNotIn("suggestion", f["body"])
        ok = self.place([finding(line=3, start_line=2)])[0]
        self.assertEqual(ok["start_line"], 2)

    def test_teto_de_inline(self):
        placed = self.place([finding(line=n) for n in (1, 2, 3, 4)], max_inline=2)
        self.assertEqual([f["kind"] for f in placed], ["inline", "inline", "general", "general"])
        self.assertEqual([f["key"] for f in placed], ["C1", "C2", "G1", "G2"])


class TextTest(unittest.TestCase):
    def test_mencoes(self):
        self.assertEqual(publish.neutralize("oi @dev e a@b.com e `@decorator`"), "oi @​dev e a@b.com e `@decorator`")

    def test_segredos(self):
        for secret in ("ghp_" + "a" * 36, "sk-ant-api03-" + "b" * 30, "AKIAABCDEFGHIJKLMNOP",
                       "xoxb-1234567890-abc", "-----BEGIN RSA PRIVATE KEY-----",
                       "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"):
            self.assertTrue(publish.find_secret([f"texto {secret} fim"]), secret)
        self.assertFalse(publish.find_secret(["nada de segredo aqui, token_id = 3"]))

    def test_corpo_agrupado_com_marcadores(self):
        p = plan()
        out = {"summary": "Resumo.", "delivery": {"verdict": "parcial", "reason": "faltou o estorno"},
               "comments": [finding()], "general": [general(timing="oportunidade", severity="AJUSTA", title="Teste")]}
        placed = publish.place_findings(out, {"src/fee.py": publish.commentable_lines(PATCH)}, [], 25)
        body = publish.build_body(p, out, placed, RUN_KEY)
        self.assertIn("### ⛔ Corrigir agora", body)
        self.assertIn("### 🏕️ Oportunidade", body)
        self.assertIn("entrega parcial", body)
        self.assertIn("id=G1 sev=AJUSTA tim=oportunidade src=negocio rule=- team=techfin", body)
        self.assertIn(lib.review_marker(RUN_KEY, "abc123"), body)
        self.assertNotIn("id=C1", body)  # o marcador do inline vai no próprio comentário

    def test_sem_achados(self):
        body = publish.build_body(plan(), {"summary": "x", "comments": [], "general": []}, [], RUN_KEY)
        self.assertTrue(body.startswith("Tudo certo por aqui 👍"))


class RunTest(unittest.TestCase):
    def setUp(self):
        clean_env()
        os.environ.update(GITHUB_TOKEN="gh", HUB_TOKEN="hub")
        self.http = FakeHttp()
        self.patch = mock.patch.object(lib, "_urlopen", self.http)
        self.patch.start()
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        self.patch.stop()
        clean_env()

    def write(self, name, data):
        path = Path(self.dir) / name
        path.write_text(json.dumps(data))
        return str(path)

    def args(self, p, output=None, extra=()):
        argv = ["--plan", self.write("plan.json", p), "--run-key", RUN_KEY, "--hub-url", "https://hub"]
        if output is not None:
            argv += ["--output-file", self.write("out.json", output)]
        argv += ["--execution-file", self.write("exec.json", [
            {"type": "system"}, {"type": "result", "total_cost_usd": 0.8, "duration_ms": 1000, "num_turns": 9,
                                 "usage": {"input_tokens": 10, "output_tokens": 20, "cache_read_input_tokens": 30,
                                           "cache_creation_input_tokens": 40}}])]
        return [*argv, *extra]

    def github_routes(self):
        self.http.add("GET", "/pulls/42/files", [{"filename": "src/fee.py", "patch": PATCH}])
        self.http.add("GET", "/pulls/42/reviews/555/comments", [
            {"id": 9001, "body": "x\n\n<!-- org-review run=r id=C1 sev=BLOQUEIA -->"}])
        self.http.add("POST", "/v1/runs", {"run_id": 1})

    def output(self):
        return {"summary": "Resumo", "delivery": {"verdict": "entrega", "reason": "ok"},
                "comments": [finding(), finding(origin="pre_existente", title="Antigo")],
                "general": [general(title="Geral", timing="oportunidade", severity="AJUSTA")],
                "report_markdown": "# rel"}

    def hub_payload(self):
        return self.http.find("POST", "/v1/runs")[-1]["body"]

    def test_publica_e_envia_ao_hub(self):
        self.github_routes()
        self.http.add("POST", "/pulls/42/reviews", {"id": 555, "html_url": "https://gh/r/555"})
        self.assertEqual(publish.main(self.args(plan(), self.output())), 0)
        review = self.http.find("POST", "/pulls/42/reviews")[0]["body"]
        self.assertEqual((review["event"], review["commit_id"], len(review["comments"])), ("COMMENT", "abc123", 1))
        self.assertIn("id=C1 sev=BLOQUEIA tim=corrigir_agora", review["comments"][0]["body"])
        payload = self.hub_payload()
        self.assertEqual(self.http.find("POST", "/v1/runs")[0]["headers"]["Authorization"], "Bearer hub")
        self.assertEqual((payload["status"], payload["review_id"], payload["event"]), ("posted", 555, "COMMENT"))
        self.assertEqual(payload["metrics"]["cost_usd"], 0.8)
        self.assertEqual(payload["metrics"]["cache_read_tokens"], 30)
        kinds = {f["key"]: (f["kind"], f["comment_id"]) for f in payload["findings"]}
        self.assertEqual(kinds, {"C1": ("inline", 9001), "R1": ("report_only", None), "G1": ("general", 555)})
        c1 = next(f for f in payload["findings"] if f["key"] == "C1")
        self.assertEqual(c1["counterpoint"]["why_it_fails"], "só na tela")
        self.assertEqual(payload["delivery"]["verdict"], "entrega")
        for key in ("run_key", "repo", "pr_number", "team", "trigger", "mode", "tier", "model", "effort",
                    "lines_changed", "files_changed", "review_url", "summary", "skip_reason", "previous_sha"):
            self.assertIn(key, payload)

    def test_fallback_422_sem_inline(self):
        self.github_routes()
        self.http.add("POST", "/pulls/42/reviews", {"message": "line"}, status=422, once=True)
        self.http.add("POST", "/pulls/42/reviews", {"id": 556, "html_url": "u"})
        publish.main(self.args(plan(), self.output()))
        posts = self.http.find("POST", "/pulls/42/reviews")
        self.assertEqual((len(posts[0]["body"]["comments"]), len(posts[1]["body"]["comments"])), (1, 0))
        self.assertIn("`src/fee.py:2`", posts[1]["body"]["body"])
        self.assertIn("id=G2", posts[1]["body"]["body"])
        kinds = {f["key"]: f["kind"] for f in self.hub_payload()["findings"]}
        self.assertEqual(kinds, {"G1": "general", "R1": "report_only", "G2": "general"})

    def test_auto_approve_sem_achados(self):
        self.github_routes()
        self.http.add("POST", "/pulls/42/reviews", {"id": 1, "html_url": "u"})
        empty = {"summary": "ok", "delivery": {"verdict": "sem_tarefa", "reason": ""}, "comments": [],
                 "general": [], "report_markdown": ""}
        publish.main(self.args(plan(auto_approve=True), empty))
        self.assertEqual(self.http.find("POST", "/pulls/42/reviews")[0]["body"]["event"], "APPROVE")

    def test_segredo_nao_publica(self):
        self.github_routes()
        out = self.output()
        out["comments"][0]["evidence"] = "token = ghp_" + "z" * 36
        publish.main(self.args(plan(), out))
        self.assertEqual(self.http.find("POST", "/pulls/42/reviews"), [])
        payload = self.hub_payload()
        self.assertEqual((payload["status"], payload["findings"]), ("failed", []))

    def test_sem_saida_estruturada(self):
        self.http.add("POST", "/v1/runs", {})
        self.http.add("POST", "/issues/42/comments", {})
        publish.main(self.args(plan(trigger="comando"), extra=["--conclusion", "failure"]))
        self.assertEqual(self.hub_payload()["status"], "failed")
        self.assertIn("Não consegui terminar", self.http.find("POST", "/issues/42/comments")[0]["body"]["body"])

    def test_skip(self):
        self.http.add("POST", "/v1/runs", {})
        publish.main(self.args(plan(run=False, skip_reason="ja_revisado", tier=None), extra=["--skip"]))
        payload = self.hub_payload()
        self.assertEqual((payload["status"], payload["skip_reason"], payload["findings"]), ("skipped", "ja_revisado", []))
        self.assertEqual(self.http.find("POST", "/issues/"), [])  # trigger auto não responde no PR

    def test_hub_fora_do_ar_nao_falha(self):
        self.http.add("GET", "/pulls/42/files", [{"filename": "src/fee.py", "patch": PATCH}])
        self.http.add("GET", "/pulls/42/reviews/555/comments", [])
        self.http.add("POST", "/pulls/42/reviews", {"id": 555, "html_url": "u"})
        self.assertEqual(publish.main(self.args(plan(), self.output())), 0)


if __name__ == "__main__":
    unittest.main()
