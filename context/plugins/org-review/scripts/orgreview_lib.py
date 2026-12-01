"""Biblioteca comum do org-review (só stdlib): config, regras, globs, git, HTTP e marcadores.

Usada por review_context.py (plano e contexto) e publish.py (publicação no PR e envio ao hub).
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import subprocess
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = PLUGIN_ROOT / "config.toml"
DEFAULT_RULES = PLUGIN_ROOT / "rules"
GITHUB_API = os.environ.get("GITHUB_API_URL", "https://api.github.com")
MARKER_PREFIX = "<!-- org-review"


# --- Config ----------------------------------------------------------------------


@dataclass
class RepoSettings:
    name: str
    short: str
    team: str
    team_name: str
    base_branches: list[str]
    trigger: str
    auto_approve: bool
    daily_budget_usd: float | None
    pci: bool
    docs_paths: list[str]
    configured: bool = True


def load_config(path: str | Path | None = None) -> dict:
    with open(path or DEFAULT_CONFIG, "rb") as fh:
        return tomllib.load(fh)


def resolve_repo(config: dict, repo: str) -> RepoSettings | None:
    """Junta defaults < time < repo. Devolve None se o repo não está em [[repos]]."""
    entry = next((r for r in config.get("repos", []) if r["name"].lower() == repo.lower()), None)
    if entry is None:
        return None
    teams = {t["id"]: t for t in config.get("teams", [])}
    team = teams.get(entry.get("team", ""), {})
    defaults = config.get("defaults", {})
    limits = config.get("limits", {})

    def pick(key, fallback):
        for source in (entry, team, defaults):
            if key in source:
                return source[key]
        return fallback

    return RepoSettings(
        name=entry["name"],
        short=entry["name"].split("/", 1)[-1],
        team=entry.get("team", "sem-time"),
        team_name=team.get("name", entry.get("team", "sem-time")),
        base_branches=list(pick("base_branches", ["main"])),
        trigger=pick("trigger", "auto"),
        auto_approve=bool(pick("auto_approve", False)),
        daily_budget_usd=team.get("daily_budget_usd", limits.get("daily_budget_usd")),
        pci=bool(entry.get("pci", False)),
        docs_paths=list(entry.get("docs_paths", [])),
    )


def default_repo(config: dict, repo: str) -> RepoSettings:
    """Para uso local num repo fora do config: padrões e só regras globais."""
    defaults = config.get("defaults", {})
    return RepoSettings(
        name=repo, short=repo.split("/", 1)[-1], team="sem-time", team_name="sem time",
        base_branches=list(defaults.get("base_branches", ["main"])), trigger="auto",
        auto_approve=False, daily_budget_usd=None, pci=False, docs_paths=[], configured=False,
    )


def matches_any(path: str, globs) -> bool:
    # fnmatch: "*" também casa "/", como no pr-reviewer.
    return any(fnmatch.fnmatchcase(path, g) for g in globs)


def ignore_globs(config: dict) -> list[str]:
    return list(config.get("ignore", {}).get("globs", []))


# --- Regras --------------------------------------------------------------------------


@dataclass
class Rule:
    id: str
    scope: str
    title: str
    severity: str
    repos: tuple[str, ...]
    paths: tuple[str, ...]
    reference: str | None
    active: bool
    text: str
    file: str = ""

    def applies_to(self, team: str, repo: str, files: list[str]) -> bool:
        if not self.active or self.scope not in ("global", team):
            return False
        short = repo.split("/", 1)[-1].lower()
        if self.repos and short not in {r.lower().split("/", 1)[-1] for r in self.repos}:
            return False
        if self.paths and not any(matches_any(f, self.paths) for f in files):
            return False
        return True


def _split(value: str | None) -> tuple[str, ...]:
    return tuple(v.strip() for v in (value or "").split(",") if v.strip())


def parse_rule(path: Path, scope: str) -> Rule:
    raw = path.read_text(encoding="utf-8")
    meta: dict[str, str] = {}
    text = raw
    if raw.startswith("---"):
        _, header, text = raw.split("---", 2)
        for line in header.strip().splitlines():
            if ":" in line:
                key, value = line.split(":", 1)
                meta[key.strip().lower()] = re.sub(r"\s+#\s.*$", "", value).strip()
    severity = meta.get("severity", "AJUSTA").upper()
    if severity not in ("BLOQUEIA", "AJUSTA"):
        raise ValueError(f"{path}: severity deve ser BLOQUEIA ou AJUSTA")
    if not meta.get("title"):
        raise ValueError(f"{path}: falta title")
    return Rule(
        id=f"{scope}/{path.stem}",
        scope=scope,
        title=meta["title"],
        severity=severity,
        repos=_split(meta.get("repos")),
        paths=_split(meta.get("paths")),
        reference=meta.get("reference") or None,
        active=meta.get("active", "true").lower() not in ("false", "no", "0", "nao", "não"),
        text=text.strip(),
        file=str(path),
    )


def load_rules(rules_dir: str | Path | None = None) -> list[Rule]:
    root = Path(rules_dir or DEFAULT_RULES)
    rules = [parse_rule(p, "global") for p in sorted((root / "global").glob("*.md"))]
    teams_dir = root / "teams"
    if teams_dir.is_dir():
        for team_dir in sorted(d for d in teams_dir.iterdir() if d.is_dir()):
            rules += [parse_rule(p, team_dir.name) for p in sorted(team_dir.glob("*.md"))]
    return rules


# --- Tiers ------------------------------------------------------------------------------


def select_tier(config: dict, lines: int, files: list[str], pci: bool) -> tuple[dict, str]:
    """Primeiro tier em que cabe; arquivo de risco e repo PCI só sobem o tier, nunca descem."""
    tiers = config["tiers"]
    names = [t["name"] for t in tiers]
    index = len(tiers) - 1
    for i, tier in enumerate(tiers):
        if lines <= tier.get("max_lines", float("inf")) and len(files) <= tier.get("max_files", float("inf")):
            index = i
            break
    reasons = [f"{lines} linhas e {len(files)} arquivos -> {names[index]}"]
    selection = config.get("selection", {})
    risky = [f for f in files if matches_any(f, selection.get("risk_globs", []))]
    if risky and selection.get("risk_tier") in names:
        floor = names.index(selection["risk_tier"])
        if floor > index:
            index = floor
            reasons.append(f"arquivo de risco ({risky[0]}) -> {names[index]}")
    if pci and selection.get("pci_min_tier") in names:
        floor = names.index(selection["pci_min_tier"])
        if floor > index:
            index = floor
            reasons.append(f"repo PCI -> {names[index]}")
    tier = dict(tiers[index])
    tier.setdefault("review_mode", "completa")
    return tier, "; ".join(reasons)


# --- Git ----------------------------------------------------------------------------------


def git(*args: str, cwd: str | None = None, check: bool = True) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if check and result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout


def numstat(range_spec: str, cwd: str | None = None) -> list[tuple[str, int, int]]:
    out = git("diff", "--numstat", "--no-renames", range_spec, cwd=cwd)
    rows = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        added, deleted, path = parts
        rows.append((path, int(added) if added.isdigit() else 0, int(deleted) if deleted.isdigit() else 0))
    return rows


def is_ancestor(old: str, new: str, cwd: str | None = None) -> bool:
    return subprocess.run(["git", "merge-base", "--is-ancestor", old, new], cwd=cwd,
                          capture_output=True).returncode == 0


def repo_from_remote(cwd: str | None = None) -> str | None:
    try:
        url = git("remote", "get-url", "origin", cwd=cwd).strip()
    except RuntimeError:
        return None
    match = re.search(r"github\.com[:/]+([^/]+/[^/]+?)(?:\.git)?/?$", url)
    return match.group(1) if match else None


# --- HTTP ---------------------------------------------------------------------------------


class HttpError(Exception):
    def __init__(self, status: int, body: str):
        super().__init__(f"HTTP {status}: {body[:300]}")
        self.status = status
        self.body = body


_urlopen = urllib.request.urlopen  # substituído nos testes


def http_json(method: str, url: str, headers: dict | None = None, body=None, timeout: float = 30):
    """Devolve (json, headers). Levanta HttpError para status >= 400."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Accept": "application/json", "User-Agent": "org-review", **(headers or {}),
        **({"Content-Type": "application/json"} if data is not None else {}),
    })
    try:
        with _urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode() or "null"
            return json.loads(raw), dict(resp.headers or {})
    except urllib.error.HTTPError as err:
        raise HttpError(err.code, err.read().decode(errors="replace")) from None


def github_headers(token: str | None) -> dict:
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def gh(method: str, path: str, token: str | None, body=None) -> object:
    data, _ = http_json(method, f"{GITHUB_API}{path}", github_headers(token), body)
    return data


def gh_paginate(path: str, token: str | None, limit_pages: int = 20) -> list:
    sep = "&" if "?" in path else "?"
    url = f"{GITHUB_API}{path}{sep}per_page=100"
    items: list = []
    for _ in range(limit_pages):
        data, headers = http_json("GET", url, github_headers(token))
        items.extend(data or [])
        link = headers.get("Link") or headers.get("link") or ""
        nxt = re.search(r'<([^>]+)>;\s*rel="next"', link)
        if not nxt:
            break
        url = nxt.group(1)
    return items


def hub_get(hub_url: str, path: str, token: str | None, params: dict, timeout: float = 5):
    query = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    data, _ = http_json("GET", f"{hub_url.rstrip('/')}{path}?{query}", headers, timeout=timeout)
    return data


# --- Marcadores -----------------------------------------------------------------------------


def marker(run_key: str, key: str, severity: str, timing: str, source: str, rule: str | None, team: str) -> str:
    return (f"{MARKER_PREFIX} run={run_key} id={key} sev={severity} tim={timing} "
            f"src={source} rule={rule or '-'} team={team} -->")


def review_marker(run_key: str, head_sha: str) -> str:
    return f"{MARKER_PREFIX} run={run_key} head={head_sha} -->"


MARKER_RE = re.compile(r"<!--\s*org-review\s+(.*?)\s*-->")


def parse_marker(text: str) -> dict | None:
    match = MARKER_RE.search(text or "")
    if not match:
        return None
    return dict(part.split("=", 1) for part in match.group(1).split() if "=" in part)


def strip_markers(text: str) -> str:
    return MARKER_RE.sub("", text or "").strip()


def write_github_output(values: dict) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as fh:
        for key, value in values.items():
            text = value if isinstance(value, str) else json.dumps(value)
            if "\n" in text:
                fh.write(f"{key}<<__ORG_REVIEW_EOF__\n{text}\n__ORG_REVIEW_EOF__\n")
            else:
                fh.write(f"{key}={text}\n")
