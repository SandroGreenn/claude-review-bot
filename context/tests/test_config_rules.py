import unittest

from tests.helpers import lib


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.config = lib.load_config()

    def test_repo_em_main(self):
        s = lib.resolve_repo(self.config, "minha-org/greenn-back")
        self.assertEqual((s.team, s.base_branches, s.pci), ("techfin", ["main"], False))
        self.assertEqual(s.docs_paths, [".eng-docs/"])

    def test_repo_usa_default_staging_e_pci(self):
        s = lib.resolve_repo(self.config, "Minha-Org/New-Checkout")
        self.assertEqual((s.team, s.base_branches, s.pci), ("checkout", ["staging"], True))

    def test_time_sobrescreve_trigger(self):
        self.assertEqual(lib.resolve_repo(self.config, "minha-org/club-back").trigger, "comando")
        self.assertEqual(lib.resolve_repo(self.config, "minha-org/gateway").trigger, "auto")

    def test_orcamento_do_time(self):
        self.assertEqual(lib.resolve_repo(self.config, "minha-org/gateway").daily_budget_usd, 15.0)
        self.assertEqual(lib.resolve_repo(self.config, "minha-org/club-back").daily_budget_usd, 20.0)

    def test_repo_desconhecido(self):
        self.assertIsNone(lib.resolve_repo(self.config, "minha-org/outro"))


class RulesTest(unittest.TestCase):
    def setUp(self):
        self.rules = {r.id: r for r in lib.load_rules()}

    def test_ids_sao_o_nome_do_arquivo(self):
        self.assertEqual(set(self.rules), {"dado-sensivel-em-log", "dinheiro-float", "dominio-sem-justificativa",
                                           "idempotencia-repasse", "ruido-rejeitado"})
        self.assertEqual(self.rules["dominio-sem-justificativa"].severity, "BLOQUEIA")

    def test_regra_sem_repos_vale_em_qualquer_repo(self):
        self.assertTrue(self.rules["dinheiro-float"].applies_to("minha-org/gateway", ["a.py"]))
        self.assertTrue(self.rules["dinheiro-float"].applies_to("minha-org/greenn-adm", ["a.py"]))

    def test_regra_de_uma_parte_do_produto(self):
        rule = self.rules["dominio-sem-justificativa"]
        self.assertTrue(rule.applies_to("minha-org/greenn-back", ["src/domain/Pix/Models/Pix.php"]))
        self.assertFalse(rule.applies_to("minha-org/greenn-back", ["app/Http/X.php"]))
        self.assertFalse(rule.applies_to("minha-org/greenn-adm", ["src/domain/X/a.php"]))

    def test_readme_nao_e_regra(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "README.md").write_text("como escrever", encoding="utf-8")
            Path(tmp, "x.md").write_text("---\ntitle: X\n---\ntexto", encoding="utf-8")
            self.assertEqual([r.id for r in lib.load_rules(tmp)], ["x"])

    def test_regra_inativa(self):
        rule = self.rules["dinheiro-float"]
        rule.active = False
        self.assertFalse(rule.applies_to("minha-org/greenn-back", ["a.py"]))


class TierTest(unittest.TestCase):
    def setUp(self):
        self.config = lib.load_config()

    def test_tamanho(self):
        self.assertEqual(lib.select_tier(self.config, 100, ["a.py"], False)[0]["name"], "small")
        self.assertEqual(lib.select_tier(self.config, 100, ["a.py"], False)[0]["review_mode"], "rapida")
        self.assertEqual(lib.select_tier(self.config, 300, ["a.py"], False)[0]["name"], "medium")
        self.assertEqual(lib.select_tier(self.config, 100, [f"f{i}.py" for i in range(8)], False)[0]["name"], "medium")
        large = lib.select_tier(self.config, 2000, ["a.py"], False)[0]
        self.assertEqual((large["name"], large["model"], large["review_mode"]), ("large", "claude-opus-5-5", "completa"))

    def test_risco_sobe_e_nunca_desce(self):
        tier, reason = lib.select_tier(self.config, 10, ["app/Services/PaymentService.php"], False)
        self.assertEqual(tier["name"], "medium")
        self.assertIn("risco", reason)
        self.assertEqual(lib.select_tier(self.config, 2000, ["app/Payment.php"], False)[0]["name"], "large")

    def test_pci(self):
        tier, reason = lib.select_tier(self.config, 10, ["a.py"], True)
        self.assertEqual(tier["name"], "medium")
        self.assertIn("PCI", reason)


class MarkerTest(unittest.TestCase):
    def test_ida_e_volta(self):
        text = "Corpo\n\n" + lib.marker("org/r#1#2", "C3", "BLOQUEIA", "corrigir_agora", "regras", "x", "techfin")
        meta = lib.parse_marker(text)
        self.assertEqual(meta, {"run": "org/r#1#2", "id": "C3", "sev": "BLOQUEIA", "tim": "corrigir_agora",
                                "src": "regras", "rule": "x", "team": "techfin"})
        self.assertEqual(lib.strip_markers(text), "Corpo")

    def test_marcador_do_review(self):
        self.assertEqual(lib.parse_marker(lib.review_marker("org/r#1#1", "abc")), {"run": "org/r#1#1", "head": "abc"})


if __name__ == "__main__":
    unittest.main()
