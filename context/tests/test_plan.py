import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import FakeHttp, clean_env, commit, lib, make_repo, write

import review_context  # noqa: E402

REPO = "minha-org/greenn-back"
BOT = "github-actions[bot]"


def run_plan(cwd, *extra, repo=REPO, base="main"):
    out = tempfile.mkdtemp()
    args = ["--cwd", cwd, "plan", "--repo", repo, "--pr", "42", "--out-dir", out, *extra]
    if base:
        args += ["--base-ref", base]
    with mock.patch("sys.stdout"):
        review_context.main(args)
    plan = json.loads((Path(out) / "plan.json").read_text())
    ctx = Path(out) / "context.md"
    return plan, ctx.read_text() if ctx.exists() else None


class PlanSemGitHubTest(unittest.TestCase):
    def setUp(self):
        clean_env()
        self.cwd, self.base, self.head = make_repo("main")

    def test_review_completo(self):
        plan, ctx = run_plan(self.cwd)
        self.assertTrue(plan["run"])
        self.assertEqual((plan["team"], plan["mode"], plan["files"]), ("techfin", "full", ["src/fee.py"]))
        self.assertEqual(plan["ignored_files"], ["tests/test_fee.py"])
        self.assertEqual(plan["lines_changed"], 20)
        self.assertEqual((plan["tier"]["name"], plan["review_mode"]), ("small", "rapida"))
        self.assertIn("global/dinheiro-float", plan["rules"])
        self.assertNotIn("techfin/dominio-sem-justificativa", plan["rules"])
        self.assertIn("origin/main...HEAD", ctx)
        self.assertIn("[global/dado-sensivel-em-log]", ctx)
        self.assertIn("`.eng-docs/`", ctx)

    def test_base_fora_do_escopo(self):
        plan, ctx = run_plan(self.cwd, base="staging")
        self.assertEqual((plan["run"], plan["skip_reason"]), (False, "base_fora_do_escopo"))
        self.assertIsNone(ctx)

    def test_repo_nao_configurado(self):
        plan, _ = run_plan(self.cwd, repo="minha-org/desconhecido")
        self.assertEqual(plan["skip_reason"], "repo_nao_configurado")

    def test_draft(self):
        self.assertEqual(run_plan(self.cwd, "--draft")[0]["skip_reason"], "draft")

    def test_trigger_comando(self):
        cwd, _, _ = make_repo("staging")
        plan, _ = run_plan(cwd, repo="minha-org/club-back", base="staging")
        self.assertEqual(plan["skip_reason"], "trigger_comando")
        plan, _ = run_plan(cwd, "--event", "comando", repo="minha-org/club-back", base="staging")
        self.assertTrue(plan["run"])

    def test_sem_codigo_de_producao(self):
        cwd, _, _ = make_repo("main")
        lib.git("rm", "-q", "src/fee.py", cwd=cwd)
        lib.git("commit", "-q", "-m", "x", cwd=cwd)
        # agora o diff contra a base só tem o teste
        self.assertEqual(run_plan(cwd)[0]["skip_reason"], "sem_codigo_de_producao")

    def test_pci_e_regra_por_path(self):
        cwd, _, _ = make_repo("staging")
        plan, _ = run_plan(cwd, repo="minha-org/gateway", base="staging")
        self.assertEqual(plan["tier"]["name"], "medium")
        write(self.cwd, "src/domain/Pix/Actions/Criar.php", "<?php\n")
        commit(self.cwd, "domain")
        plan, ctx = run_plan(self.cwd)
        self.assertIn("techfin/dominio-sem-justificativa", plan["rules"])
        self.assertIn("domínio de fato", ctx)

    def test_diff_grande(self):
        write(self.cwd, "src/big.py", "x\n" * 6000)
        commit(self.cwd, "big")
        self.assertEqual(run_plan(self.cwd)[0]["skip_reason"], "diff_grande")


class PlanComGitHubTest(unittest.TestCase):
    def setUp(self):
        clean_env()
        os.environ["GH_TOKEN"] = "t"
        self.cwd, self.base, self.first = make_repo("main")
        self.http = FakeHttp()
        self.patch = mock.patch.object(lib, "_urlopen", self.http)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        clean_env()

    def routes(self, reviewed_sha, body="<!-- org-review run=x head=y -->", user=BOT):
        self.http.add("GET", "/pulls/42/reviews", [{"user": {"login": user}, "commit_id": reviewed_sha, "body": body}])
        self.http.add("GET", "/pulls/42/comments", [
            {"user": {"login": BOT}, "path": "src/fee.py", "line": 3,
             "body": "Isso pode dar null.\n\n<!-- org-review run=x id=C1 -->"},
            {"user": {"login": "dev"}, "path": "src/fee.py", "line": 3, "body": "ok"}])
        self.http.add("GET", "/pulls/42", {"title": "Ajusta taxa", "user": {"login": "dev"}, "draft": False,
                                           "base": {"ref": "main"}, "body": "Tarefa https://app.clickup.com/t/86abc12"})

    def test_ja_revisado(self):
        self.routes(self.first)
        self.assertEqual(run_plan(self.cwd, base=None)[0]["skip_reason"], "ja_revisado")

    def test_incremental(self):
        self.routes(self.first)
        write(self.cwd, "src/fee.py", "mudou\n" + Path(self.cwd, "src/fee.py").read_text())
        write(self.cwd, "src/outro.py", "a\n")
        commit(self.cwd, "segundo")
        plan, ctx = run_plan(self.cwd, base=None)
        self.assertEqual((plan["mode"], plan["previous_sha"]), ("incremental", self.first))
        self.assertEqual(sorted(plan["files"]), ["src/fee.py", "src/outro.py"])
        self.assertEqual(plan["lines_changed"], 2)
        self.assertEqual((plan["pr_title"], plan["pr_author"]), ("Ajusta taxa", "dev"))
        self.assertIn("Re-review", ctx)
        self.assertIn("Isso pode dar null.", ctx)
        self.assertNotIn("id=C1", ctx)

    def test_nada_novo(self):
        self.routes(self.first)
        write(self.cwd, "tests/test_fee.py", "def test(): assert True\n")
        commit(self.cwd, "só teste")
        self.assertEqual(run_plan(self.cwd, base=None)[0]["skip_reason"], "nada_novo")

    def test_review_de_outro_bot_nao_conta(self):
        self.routes(self.first, body="review de outra ferramenta")
        self.assertTrue(run_plan(self.cwd, base=None)[0]["run"])

    def test_rebase_volta_para_completo(self):
        self.routes("f" * 40)
        plan, _ = run_plan(self.cwd, base=None)
        self.assertEqual((plan["run"], plan["mode"]), (True, "full"))

    def test_hub_preflight_bloqueia_e_memoria(self):
        self.routes("f" * 40)
        self.http.routes.insert(0, {"method": "GET", "part": "/v1/preflight", "status": 200, "once": False,
                                    "response": {"allowed": False, "reason": "orcamento"}})
        plan, _ = run_plan(self.cwd, "--hub-url", "https://hub", base=None)
        self.assertEqual(plan["skip_reason"], "orcamento")

    def test_hub_fora_do_ar_nao_bloqueia(self):
        self.routes("f" * 40)  # sem rota para o hub: URLError
        plan, ctx = run_plan(self.cwd, "--hub-url", "https://hub", base=None)
        self.assertTrue(plan["run"])
        self.assertNotIn("Memória de descartes", ctx)

    def test_memoria_e_clickup_como_dado(self):
        self.routes("f" * 40)
        os.environ["CLICKUP_TOKEN"] = "ck"
        self.http.routes.insert(0, {"method": "GET", "part": "/v1/memory", "status": 200, "once": False,
                                    "response": {"memories": [{"path": "src/fee.py", "source": "negocio", "rule": None,
                                                               "title": "Arredondamento", "reason": "exigido pelo adquirente"}]}})
        self.http.routes.insert(0, {"method": "GET", "part": "/v1/preflight", "status": 200, "once": False,
                                    "response": {"allowed": True}})
        self.http.add("GET", "api.clickup.com/api/v2/task/86abc12", {"name": "Taxa nova", "text_content": "Cobrar 2%"})
        plan, ctx = run_plan(self.cwd, "--hub-url", "https://hub", base=None)
        self.assertEqual(plan["clickup_task"], "86abc12")
        self.assertIn("exigido pelo adquirente", ctx)
        self.assertIn("Cobrar 2%", ctx)
        self.assertEqual(self.http.find("GET", "clickup")[0]["headers"].get("Authorization"), "ck")


class ContextLocalTest(unittest.TestCase):
    def test_context_local_pelo_remote(self):
        clean_env()
        cwd, _, _ = make_repo("main")
        lib.git("remote", "add", "origin", "git@github.com:minha-org/greenn-back.git", cwd=cwd)
        with mock.patch("sys.stdout") as out:
            review_context.main(["--cwd", cwd, "context", "--head", "HEAD"])
        text = "".join(call.args[0] for call in out.write.call_args_list)
        self.assertIn("`minha-org/greenn-back`", text)
        self.assertIn("Execução local", text)
        self.assertIn("rapida", text)

    def test_context_local_repo_fora_do_config(self):
        clean_env()
        cwd, _, _ = make_repo("main")
        lib.git("remote", "add", "origin", "https://github.com/outra/coisa.git", cwd=cwd)
        with mock.patch("sys.stdout") as out:
            self.assertEqual(review_context.main(["--cwd", cwd, "context"]), 2)  # padrão staging não existe
            review_context.main(["--cwd", cwd, "context", "--base", "main"])
        text = "".join(call.args[0] for call in out.write.call_args_list)
        self.assertIn("fora do `config.toml`", text)
        self.assertNotIn("techfin/", text)


if __name__ == "__main__":
    unittest.main()
