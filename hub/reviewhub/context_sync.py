"""Espelha o repo de contexto (config.toml + regras) nas tabelas context_*.

O repo de contexto é a fonte única de times, repositórios e regras (docs/contrato.md, seções 1 e 2).
O hub só lê: nunca escreve nele.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import sqlite3
import subprocess
import tomllib
from datetime import datetime, timezone
from pathlib import Path

from . import db

log = logging.getLogger("reviewhub.context")

PLUGIN_DIR = Path("plugins/org-review")
CONFIG_FILE = PLUGIN_DIR / "config.toml"
RULES_DIR = PLUGIN_DIR / "rules"


def _git(args: list[str], token: str | None, cwd: Path | None = None) -> None:
    cmd = ["git"]
    if token:
        # Token só no header da requisição: não fica gravado na URL do remote nem no .git/config.
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        cmd += ["-c", f"http.extraHeader=Authorization: Basic {basic}"]
    cmd += args
    subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, timeout=120,
                   env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})


def update_checkout(context_dir: Path, repo_url: str | None, token: str | None) -> None:
    """Clona (primeira vez) ou atualiza (pull --ff-only) o repo de contexto."""
    if not repo_url:
        return
    if (context_dir / ".git").is_dir():
        _git(["-C", str(context_dir), "pull", "-q", "--ff-only"], token)
    else:
        context_dir.parent.mkdir(parents=True, exist_ok=True)
        _git(["clone", "-q", "--depth", "1", repo_url, str(context_dir)], token)


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    meta: dict[str, str] = {}
    for i, raw in enumerate(lines[1:], start=1):
        if raw.strip() == "---":
            return meta, "\n".join(lines[i + 1:]).strip()
        if ":" in raw:
            key, _, value = raw.partition(":")
            meta[key.strip().lower()] = re.sub(r"\s+#\s.*$", "", value).strip()
    return {}, text


def _split(value: str | None) -> list[str]:
    return [item.strip() for item in (value or "").split(",") if item.strip()]


def load_rules(root: Path) -> list[dict]:
    rules_dir = root / RULES_DIR
    out = []
    for path in sorted(rules_dir.rglob("*.md")):
        rel = path.relative_to(rules_dir)
        parts = rel.parts
        if parts[0] == "global" and len(parts) == 2:
            scope = "global"
        elif parts[0] == "teams" and len(parts) == 3:
            scope = parts[1]
        else:
            continue  # README e arquivos fora do layout
        meta, body = parse_frontmatter(path.read_text(encoding="utf-8"))
        if not meta.get("title"):
            log.warning("regra sem title ignorada: %s", rel)
            continue
        out.append({
            "id": f"{scope}/{path.stem}",
            "scope": scope,
            "title": meta["title"],
            "severity": meta.get("severity") or None,
            "repos": _split(meta.get("repos")),
            "paths": _split(meta.get("paths")),
            "reference": meta.get("reference") or None,
            "active": meta.get("active", "true").lower() not in ("false", "0", "no", "nao", "não"),
            "file_path": str(PLUGIN_DIR / "rules" / rel),
            "body": body,
        })
    return out


def web_url(repo_url: str | None) -> str | None:
    """https://x-access-token@github.com/org/repo.git -> https://github.com/org/repo"""
    if not repo_url:
        return None
    url = re.sub(r"^git@github\.com:", "https://github.com/", repo_url)
    url = re.sub(r"https://[^@/]+@", "https://", url)
    return re.sub(r"\.git$", "", url)


def load(conn: sqlite3.Connection, root: Path, repo_web_url: str | None = None) -> dict:
    """Lê config.toml e regras de `root` e substitui as tabelas context_* numa transação."""
    config = tomllib.loads((root / CONFIG_FILE).read_text(encoding="utf-8"))
    rules = load_rules(root)
    defaults = config.get("defaults", {})
    limits = config.get("limits", {})
    teams = config.get("teams", [])
    repos = config.get("repos", [])
    meta = {
        "org": config.get("org"),
        "bot_login": config.get("bot_login"),
        "daily_budget_usd": limits.get("daily_budget_usd"),
        "default_base_branches": json.dumps(defaults.get("base_branches", [])),
        "context_repo_url": repo_web_url,
        "synced_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    with db.tx(conn):
        for table in ("context_meta", "context_teams", "context_repos", "context_rules"):
            conn.execute(f"DELETE FROM {table}")
        conn.executemany("INSERT INTO context_meta (key, value) VALUES (?, ?)",
                         [(k, None if v is None else str(v)) for k, v in meta.items()])
        conn.executemany(
            "INSERT INTO context_teams (id, name, daily_budget_usd, trigger, auto_approve) VALUES (?, ?, ?, ?, ?)",
            [(t["id"], t.get("name", t["id"]), t.get("daily_budget_usd"), t.get("trigger"),
              None if t.get("auto_approve") is None else int(t["auto_approve"])) for t in teams],
        )
        conn.executemany(
            "INSERT INTO context_repos (name, team, base_branches, pci, docs_paths) VALUES (?, ?, ?, ?, ?)",
            [(r["name"], r.get("team"), json.dumps(r.get("base_branches", defaults.get("base_branches", []))),
              int(bool(r.get("pci"))), json.dumps(r.get("docs_paths", []))) for r in repos],
        )
        conn.executemany(
            "INSERT INTO context_rules (id, scope, title, severity, repos, paths, reference, active, file_path, body)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(r["id"], r["scope"], r["title"], r["severity"], json.dumps(r["repos"]), json.dumps(r["paths"]),
              r["reference"], int(r["active"]), r["file_path"], r["body"]) for r in rules],
        )
    return {"teams": len(teams), "repos": len(repos), "rules": len(rules)}


def sync(conn: sqlite3.Connection, context_dir: str | Path | None = None, repo_url: str | None = None,
         token: str | None = None, pull: bool = True) -> dict | None:
    """Atualiza o checkout (se houver URL) e recarrega as tabelas. Sem diretório configurado, não faz nada."""
    context_dir = context_dir or os.environ.get("CONTEXT_DIR")
    repo_url = repo_url if repo_url is not None else os.environ.get("CONTEXT_REPO_URL")
    token = token if token is not None else os.environ.get("CONTEXT_TOKEN")
    if not context_dir:
        return None
    root = Path(context_dir)
    if pull:
        update_checkout(root, repo_url, token)
    if not (root / CONFIG_FILE).is_file():
        log.warning("config.toml não encontrado em %s", root / CONFIG_FILE)
        return None
    web = os.environ.get("CONTEXT_REPO_WEB_URL") or web_url(repo_url)
    return load(conn, root, web)
