"""Cálculos das rotas do painel (docs/contrato.md, seção 8)."""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from datetime import date, timedelta
from typing import Callable

from . import db
from .models import SEVERITY_LABELS, SKIP_LABELS, SOURCE_LABELS, TIMING_LABELS

OUTCOMES = ("useful", "rejected", "ignored", "pending")
LOW_SAMPLE = 5
PUBLISHED = "kind IN ('inline', 'general')"


# --------------------------------------------------------------------------- filtros

def period_bounds(start: str | None, end: str | None, today: date | None = None) -> tuple[str, str]:
    today = today or date.today()
    end_d = date.fromisoformat(end) if end else today
    start_d = date.fromisoformat(start) if start else end_d - timedelta(days=29)
    if start_d > end_d:
        start_d, end_d = end_d, start_d
    return start_d.isoformat(), end_d.isoformat()


def _filter(team: str | None, start: str, end: str, day_col: str = "run_day", team_col: str = "team") -> tuple[str, list]:
    sql = f"{day_col} BETWEEN ? AND ?"
    params: list = [start, end]
    if team:
        sql += f" AND {team_col} = ?"
        params.append(team)
    return sql, params


def _runs_filter(team, start, end) -> tuple[str, list]:
    return _filter(team, start, end, day_col="date(created_at)")


# --------------------------------------------------------------------------- rótulos

def labels(conn: sqlite3.Connection) -> dict[str, Callable[[str], str]]:
    rules = {r["id"]: r["title"] for r in conn.execute("SELECT id, title FROM context_rules")}
    teams = {t["id"]: t["name"] for t in conn.execute("SELECT id, name FROM context_teams")}
    return {
        "source": lambda k: SOURCE_LABELS.get(k, k),
        "severity": lambda k: SEVERITY_LABELS.get(k, k),
        "timing": lambda k: TIMING_LABELS.get(k, k),
        "rule": lambda k: rules.get(k, k),
        "team": lambda k: teams.get(k, k),
        "plain": lambda k: k,
    }


def _empty_group(key: str, label: str) -> dict:
    return {"key": key, "label": label, **{o: 0 for o in OUTCOMES}, "judged": 0, "hit_rate": None, "low_sample": True}


def _finish(group: dict) -> dict:
    judged = group["useful"] + group["rejected"] + group["ignored"]
    group["judged"] = judged
    group["hit_rate"] = round(group["useful"] / judged, 3) if judged else None
    group["low_sample"] = judged < LOW_SAMPLE
    return group


def group_by(rows: list[dict], field: str, label: Callable[[str], str]) -> list[dict]:
    groups: dict[str, dict] = {}
    for r in rows:
        key = r.get(field)
        if key is None or r["outcome"] not in OUTCOMES:
            continue
        g = groups.setdefault(key, _empty_group(key, label(key)))
        g[r["outcome"]] += 1
    return sorted((_finish(g) for g in groups.values()), key=lambda g: (-g["judged"], -g["pending"], g["key"]))


def total_group(rows: list[dict]) -> dict:
    g = _empty_group("total", "Total")
    for r in rows:
        if r["outcome"] in OUTCOMES:
            g[r["outcome"]] += 1
    return _finish(g)


def published(conn: sqlite3.Connection, team: str | None, start: str, end: str) -> list[dict]:
    where, params = _filter(team, start, end)
    return db.rows(conn, f"SELECT * FROM v_finding_outcome WHERE {PUBLISHED} AND {where}", params)


# --------------------------------------------------------------------------- rotas

def meta(conn: sqlite3.Connection, user: str | None) -> dict:
    m = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM context_meta")}
    return {
        "user": user,
        "teams": db.rows(conn, "SELECT id, name FROM context_teams ORDER BY name"),
        "repos": [{"name": r["name"], "team": r["team"], "base_branches": json.loads(r["base_branches"])}
                  for r in conn.execute("SELECT * FROM context_repos ORDER BY name")],
        "context_repo_url": m.get("context_repo_url"),
        "synced_at": m.get("synced_at"),
    }


def _team_budget(conn: sqlite3.Connection, team: str | None) -> float | None:
    row = conn.execute("SELECT daily_budget_usd FROM context_teams WHERE id = ?", (team,)).fetchone() if team else None
    if row and row["daily_budget_usd"] is not None:
        return float(row["daily_budget_usd"])
    default = conn.execute("SELECT value FROM context_meta WHERE key = 'daily_budget_usd'").fetchone()
    return float(default["value"]) if default and default["value"] not in (None, "None") else None


def overview(conn: sqlite3.Connection, team: str | None, start: str | None, end: str | None,
             today: date | None = None) -> dict:
    start, end = period_bounds(start, end, today)
    rw, rp = _runs_filter(team, start, end)
    status = {r["status"]: r["n"] for r in conn.execute(f"SELECT status, COUNT(*) AS n FROM runs WHERE {rw} GROUP BY status", rp)}
    cost = conn.execute(f"SELECT COALESCE(SUM(cost_usd), 0) FROM runs WHERE {rw}", rp).fetchone()[0]
    rows = published(conn, team, start, end)
    lab = labels(conn)
    by_team = []
    run_stats = {r["team"]: r for r in db.rows(conn, f"""
        SELECT team, SUM(status != 'skipped') AS runs, COALESCE(SUM(cost_usd), 0) AS cost_usd
        FROM runs WHERE {rw} GROUP BY team""", rp)}
    groups = {g["key"]: g for g in group_by(rows, "team", lab["team"])}
    for key in sorted(set(groups) | {k for k in run_stats if k}):
        g = groups.get(key) or _finish(_empty_group(key, lab["team"](key)))
        st = run_stats.get(key, {"runs": 0, "cost_usd": 0})
        by_team.append({**g, "runs": st["runs"] or 0, "cost_usd": round(st["cost_usd"] or 0, 4),
                        "budget_usd": _team_budget(conn, key)})
    return {
        "period": {"start": start, "end": end},
        "runs": {s: status.get(s, 0) for s in ("posted", "skipped", "failed")},
        "cost_usd": round(cost or 0, 4),
        "comments": len(rows),
        "quality": total_group(rows),
        "by_team": by_team,
    }


def _week_rows(rows: list[dict]) -> list[dict]:
    weeks: dict[str, dict] = defaultdict(lambda: {o: 0 for o in OUTCOMES})
    for r in rows:
        if r["outcome"] in OUTCOMES:
            weeks[r["run_week"]][r["outcome"]] += 1
    return [{"week": w, **counts} for w, counts in sorted(weeks.items())]


def _error_rate(counts: dict) -> float | None:
    judged = counts["useful"] + counts["rejected"] + counts["ignored"]
    return (counts["rejected"] + counts["ignored"]) / judged if judged else None


def attention(conn: sqlite3.Connection, team: str | None, today: date | None = None) -> dict:
    """Mesmos alertas do pr-reviewer: erro subindo, origem/regra que sumiu e dev que repete o mesmo tipo."""
    today = today or date.today()
    now_start = (today - timedelta(days=27)).isoformat()
    before_start = (today - timedelta(days=55)).isoformat()
    before_end = (today - timedelta(days=28)).isoformat()
    lab = labels(conn)
    rows = published(conn, team, before_start, today.isoformat())

    def window(r):
        return "now" if r["run_day"] >= now_start else ("before" if r["run_day"] <= before_end else None)

    stats: dict[tuple[str, str], dict] = defaultdict(lambda: {"now": {o: 0 for o in OUTCOMES},
                                                             "before": {o: 0 for o in OUTCOMES}})
    for r in rows:
        w = window(r)
        if w is None:
            continue
        for dim in ("source", "rule"):
            if r.get(dim):
                stats[(dim, r[dim])][w][r["outcome"]] += 1

    rising, vanished = [], []
    for (dim, key), s in sorted(stats.items()):
        label = lab[dim](key)
        judged_now = sum(s["now"][o] for o in ("useful", "rejected", "ignored"))
        judged_before = sum(s["before"][o] for o in ("useful", "rejected", "ignored"))
        if judged_now >= 3 and judged_before >= 3:
            rate_now, rate_before = _error_rate(s["now"]), _error_rate(s["before"])
            if rate_now - rate_before >= 0.20:
                rising.append({"key": key, "label": label, "kind": dim,
                               "rate_now": round(rate_now, 3), "rate_before": round(rate_before, 3)})
        before_total = sum(s["before"].values())
        if before_total >= 3 and sum(s["now"].values()) == 0:
            vanished.append({"key": key, "label": label, "kind": dim, "before": before_total})

    since = (today - timedelta(days=13)).isoformat()
    counts: dict[tuple[str, str, str], int] = defaultdict(int)
    for r in rows:
        dev = r.get("pr_author")
        if r["run_day"] < since or not dev or dev.endswith("[bot]"):
            continue
        if r.get("source"):
            counts[(dev, "source", r["source"])] += 1
        if r.get("rule"):
            counts[(dev, "rule", r["rule"])] += 1
    repeats = [{"dev": dev, "key": key, "label": lab[dim](key), "kind": dim, "count": n}
               for (dev, dim, key), n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])) if n >= 3]
    return {"rising": rising, "vanished": vanished, "repeats": repeats}


def quality(conn: sqlite3.Connection, team: str | None, start: str | None, end: str | None,
            today: date | None = None) -> dict:
    start, end = period_bounds(start, end, today)
    rows = published(conn, team, start, end)
    lab = labels(conn)
    return {
        "period": {"start": start, "end": end},
        "total": total_group(rows),
        "by_week": _week_rows(rows),
        "by_source": group_by(rows, "source", lab["source"]),
        "by_severity": group_by(rows, "severity", lab["severity"]),
        "by_timing": group_by(rows, "timing", lab["timing"]),
        "by_rule": group_by(rows, "rule", lab["rule"]),
        "by_model": group_by(rows, "model", lab["plain"]),
        "by_team": group_by(rows, "team", lab["team"]),
        "by_repo": group_by(rows, "repo", lab["plain"]),
        "attention": attention(conn, team, date.fromisoformat(end)),
    }


# --------------------------------------------------------------------------- devs

# "Tipo" do apontamento: a regra citada, ou a lente quando não há regra.
# "Procedente" = publicado e não contestado (acerto, ignorado ou aguardando): o bot pode ter errado só nos contestados.

def _is_dev(login: str | None) -> bool:
    return bool(login) and not login.endswith("[bot]")


def _type_of(row: dict, lab: dict) -> tuple[str, str, str]:
    if row.get("rule"):
        return f"rule:{row['rule']}", "rule", lab["rule"](row["rule"])
    return f"source:{row['source']}", "source", lab["source"](row["source"] or "")


def _prs_by_dev(conn: sqlite3.Connection, team: str | None, start: str, end: str) -> dict[str, int]:
    rw, rp = _runs_filter(team, start, end)
    return {r["pr_author"]: r["prs"] for r in db.rows(conn, f"""
        SELECT pr_author, COUNT(DISTINCT repo || '#' || pr_number) AS prs FROM runs
        WHERE {rw} AND status = 'posted' AND pr_author IS NOT NULL GROUP BY pr_author""", rp)}


def _type_groups(rows: list[dict], lab: dict) -> list[dict]:
    groups: dict[str, dict] = {}
    for r in rows:
        key, kind, label = _type_of(r, lab)
        g = groups.setdefault(key, {"key": key, "kind": kind, "label": label, **{o: 0 for o in OUTCOMES},
                                    "total": 0, "valid": 0, "blocking": 0, "devs": set()})
        g[r["outcome"]] += 1
        g["total"] += 1
        if r["outcome"] != "rejected":
            g["valid"] += 1
            g["blocking"] += r["severity"] == "BLOQUEIA"
            g["devs"].add(r["pr_author"])
    out = []
    for g in groups.values():
        g["devs"] = len(g["devs"])
        out.append(g)
    return sorted(out, key=lambda g: (-g["valid"], -g["total"], g["label"]))


def devs(conn: sqlite3.Connection, team: str | None, start: str | None, end: str | None,
         today: date | None = None) -> dict:
    """O que mais volta nos reviews e para quem: tipos de apontamento por frequência e por autor do PR."""
    start, end = period_bounds(start, end, today)
    lab = labels(conn)
    rows = [r for r in published(conn, team, start, end) if _is_dev(r["pr_author"])]
    prs = _prs_by_dev(conn, team, start, end)
    by_dev: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_dev[r["pr_author"]].append(r)
    total_prs = sum(n for d, n in prs.items() if _is_dev(d))
    total_valid = sum(r["outcome"] != "rejected" for r in rows)
    out = []
    for dev in sorted(set(by_dev) | {d for d in prs if _is_dev(d)}):
        dev_rows = by_dev.get(dev, [])
        types = _type_groups(dev_rows, lab)
        valid = sum(t["valid"] for t in types)
        n_prs = prs.get(dev, 0)
        out.append({
            "dev": dev, "prs": n_prs, "findings": len(dev_rows), "valid": valid,
            "blocking": sum(t["blocking"] for t in types),
            "per_pr": round(valid / n_prs, 2) if n_prs else None,
            **{o: sum(t[o] for t in types) for o in OUTCOMES},
            "types": {t["key"]: t["valid"] for t in types if t["valid"]},
            "top_types": [{"key": t["key"], "label": t["label"], "valid": t["valid"]} for t in types[:3] if t["valid"]],
            "low_sample": n_prs < 3,
        })
    out.sort(key=lambda d: (-d["valid"], d["dev"]))
    return {
        "period": {"start": start, "end": end},
        "org": {"prs": total_prs, "valid": total_valid,
                "per_pr": round(total_valid / total_prs, 2) if total_prs else None},
        "types": _type_groups(rows, lab),
        "devs": out,
    }


DEV_FINDING_FIELDS = ("run_id", "repo", "pr_number", "pr_title", "run_day", "key", "kind", "path", "line", "title",
                      "severity", "timing", "source", "rule", "outcome", "comment_url", "review_url",
                      "reply_verdict", "reply_reason")


def dev_detail(conn: sqlite3.Connection, login: str, team: str | None, start: str | None, end: str | None,
               today: date | None = None) -> dict:
    """Visão de um dev: o que volta nos PRs dele, comparado com a média do time ou da org no mesmo período."""
    start, end = period_bounds(start, end, today)
    lab = labels(conn)
    rows = [r for r in published(conn, team, start, end) if _is_dev(r["pr_author"])]
    mine = [r for r in rows if r["pr_author"] == login]
    prs = _prs_by_dev(conn, team, start, end)
    my_prs = prs.get(login, 0)
    all_prs = sum(n for d, n in prs.items() if _is_dev(d))
    org_types = {t["key"]: t for t in _type_groups(rows, lab)}
    types = []
    for t in _type_groups(mine, lab):
        org = org_types.get(t["key"])
        per_pr = t["valid"] / my_prs if my_prs else None
        org_per_pr = org["valid"] / all_prs if org and all_prs else None
        types.append({**t, "per_pr": round(per_pr, 2) if per_pr is not None else None,
                      "org_per_pr": round(org_per_pr, 2) if org_per_pr is not None else None,
                      "vs_org": round(per_pr / org_per_pr, 2) if per_pr is not None and org_per_pr else None})
    valid = sum(t["valid"] for t in types)
    org_valid = sum(r["outcome"] != "rejected" for r in rows)
    findings = []
    for r in sorted(mine, key=lambda r: (r["run_created_at"], r["key"]), reverse=True)[:200]:
        key, _, label = _type_of(r, lab)
        findings.append({**{f: r.get(f) for f in DEV_FINDING_FIELDS}, "type_key": key, "type_label": label})
    return {
        "period": {"start": start, "end": end},
        "dev": login,
        "prs": my_prs,
        "findings": len(mine),
        "valid": valid,
        "blocking": sum(t["blocking"] for t in types),
        "per_pr": round(valid / my_prs, 2) if my_prs else None,
        "org_per_pr": round(org_valid / all_prs, 2) if all_prs else None,
        "low_sample": my_prs < 3,
        "quality": total_group(mine),
        "types": types,
        "by_week": _week_rows(mine),
        "by_severity": group_by(mine, "severity", lab["severity"]),
        "by_repo": group_by(mine, "repo", lab["plain"]),
        "items": findings,
    }


def usage(conn: sqlite3.Connection, team: str | None, start: str | None, end: str | None,
          today: date | None = None) -> dict:
    start, end = period_bounds(start, end, today)
    rw, rp = _runs_filter(team, start, end)
    lab = labels(conn)
    ran = f"{rw} AND status != 'skipped'"

    by_team = [{"key": r["team"], "label": lab["team"](r["team"]), "runs": r["runs"],
                "cost_usd": round(r["cost"] or 0, 4), "budget_usd": _team_budget(conn, r["team"])}
               for r in db.rows(conn, f"SELECT team, COUNT(*) AS runs, SUM(cost_usd) AS cost FROM runs "
                                      f"WHERE {ran} AND team IS NOT NULL GROUP BY team ORDER BY cost DESC", rp)]
    comments_by_dev = {r["pr_author"]: r["n"] for r in db.rows(conn, f"""
        SELECT pr_author, COUNT(*) AS n FROM v_finding_outcome
        WHERE {PUBLISHED} AND {_filter(team, start, end)[0]} GROUP BY pr_author""", _filter(team, start, end)[1])}
    by_dev = [{"key": r["pr_author"], "runs": r["runs"], "comments": comments_by_dev.get(r["pr_author"], 0)}
              for r in db.rows(conn, f"SELECT pr_author, COUNT(*) AS runs FROM runs WHERE {ran} "
                                     f"AND pr_author IS NOT NULL GROUP BY pr_author ORDER BY runs DESC", rp)]
    by_repo = [{"key": r["repo"], "runs": r["runs"], "cost_usd": round(r["cost"] or 0, 4)}
               for r in db.rows(conn, f"SELECT repo, COUNT(*) AS runs, SUM(cost_usd) AS cost FROM runs "
                                      f"WHERE {ran} GROUP BY repo ORDER BY runs DESC", rp)]

    def by(field: str) -> list[dict]:
        out = []
        for r in db.rows(conn, f"""
            SELECT {field} AS key, COUNT(*) AS runs, SUM(COALESCE(input_tokens, 0) + COALESCE(cache_read_tokens, 0)
                   + COALESCE(cache_creation_tokens, 0)) AS input_tokens,
                   SUM(COALESCE(output_tokens, 0)) AS output_tokens, SUM(cost_usd) AS cost
            FROM runs WHERE {ran} AND {field} IS NOT NULL GROUP BY {field} ORDER BY runs DESC""", rp):
            cost = r["cost"] or 0
            out.append({"key": r["key"], "runs": r["runs"], "input_tokens": r["input_tokens"] or 0,
                        "output_tokens": r["output_tokens"] or 0, "cost_usd": round(cost, 4),
                        "avg_cost_usd": round(cost / r["runs"], 4) if r["runs"] else None})
        return out

    estimated = {r["day"]: r for r in db.rows(conn, f"""
        SELECT date(created_at) AS day, SUM(cost_usd) AS cost, SUM(status != 'skipped') AS runs
        FROM runs WHERE {rw} GROUP BY day""", rp)}
    billed = {} if team else {r["day"]: r["amount"] for r in db.rows(conn, """
        SELECT day, SUM(amount_usd) AS amount FROM anthropic_daily_cost WHERE day BETWEEN ? AND ? GROUP BY day""",
        (start, end))}
    daily = []
    d, last = date.fromisoformat(start), date.fromisoformat(end)
    while d <= last:
        key = d.isoformat()
        e = estimated.get(key)
        daily.append({"day": key, "estimated_usd": round(e["cost"] or 0, 4) if e else 0,
                      "billed_usd": round(billed[key], 4) if key in billed else None,
                      "runs": (e["runs"] or 0) if e else 0})
        d += timedelta(days=1)

    skips = [{"key": r["skip_reason"], "label": SKIP_LABELS.get(r["skip_reason"], r["skip_reason"]), "count": r["n"]}
             for r in db.rows(conn, f"SELECT skip_reason, COUNT(*) AS n FROM runs WHERE {rw} AND status = 'skipped' "
                                    f"AND skip_reason IS NOT NULL GROUP BY skip_reason ORDER BY n DESC", rp)]
    return {"period": {"start": start, "end": end}, "by_team": by_team, "by_dev": by_dev, "by_repo": by_repo,
            "by_model": by("model"), "by_tier": by("tier"), "daily": daily, "skips": skips}


def rules(conn: sqlite3.Connection, team: str | None, start: str | None, end: str | None,
          today: date | None = None) -> dict:
    start, end = period_bounds(start, end, today)
    base = conn.execute("SELECT value FROM context_meta WHERE key = 'context_repo_url'").fetchone()
    base_url = base["value"] if base else None
    groups = {g["key"]: g for g in group_by(published(conn, team, start, end), "rule", lambda k: k)}
    out = []
    # Regras são da organização: a lista é sempre a mesma; o filtro de time só muda os números.
    for r in db.rows(conn, "SELECT * FROM context_rules ORDER BY id"):
        g = groups.get(r["id"]) or _finish(_empty_group(r["id"], r["title"]))
        out.append({
            **g, "id": r["id"], "label": r["title"], "title": r["title"], "severity": r["severity"],
            "repos": json.loads(r["repos"]), "paths": json.loads(r["paths"]),
            "reference": r["reference"], "active": bool(r["active"]),
            "url": f"{base_url}/blob/main/{r['file_path']}" if base_url else None,
            "comments": g["useful"] + g["rejected"] + g["ignored"] + g["pending"],
        })
    return {"period": {"start": start, "end": end},
            "new_rule_url": f"{base_url}/new/main/plugins/org-review/rules" if base_url else None,
            "rules": out}


RUN_LIST_FIELDS = ("id", "run_key", "repo", "pr_number", "pr_title", "pr_author", "team", "status", "skip_reason",
                   "mode", "tier", "model", "cost_usd", "duration_ms", "created_at", "review_url", "backfilled")


def runs(conn: sqlite3.Connection, team: str | None = None, repo: str | None = None, status: str | None = None,
         limit: int = 50, start: str | None = None, end: str | None = None, today: date | None = None) -> dict:
    start, end = period_bounds(start, end, today)
    where, params = _filter(team, start, end, day_col="date(r.created_at)", team_col="r.team")
    if repo:
        where += " AND r.repo = ?"
        params.append(repo)
    if status:
        where += " AND r.status = ?"
        params.append(status)
    sql = f"""
        SELECT r.*, (SELECT COUNT(*) FROM findings f WHERE f.run_id = r.id AND f.{PUBLISHED}) AS comments
        FROM runs r WHERE {where} ORDER BY r.created_at DESC, r.id DESC LIMIT ?"""
    out = []
    for r in db.rows(conn, sql, params + [max(1, min(limit, 500))]):
        item = {k: r[k] for k in RUN_LIST_FIELDS}
        item["backfilled"] = bool(item["backfilled"])
        item["comments"] = r["comments"]
        out.append(item)
    return {"runs": out}


FINDING_FIELDS = ("key", "kind", "path", "line", "start_line", "severity", "timing", "origin", "source", "title",
                  "rule", "body", "evidence", "customer_impact", "comment_url", "outcome", "reply_verdict",
                  "reply_reason", "reply_author", "reply_text", "thumbs_up", "thumbs_down", "code_changed",
                  "mentioned_changed", "resolved", "final", "backfilled")


def run_detail(conn: sqlite3.Connection, run_id: int) -> dict | None:
    r = conn.execute(f"""
        SELECT r.*, (SELECT COUNT(*) FROM findings f WHERE f.run_id = r.id AND f.{PUBLISHED}) AS comments
        FROM runs r WHERE r.id = ?""", (run_id,)).fetchone()
    if r is None:
        return None
    r = dict(r)
    item = {k: r[k] for k in RUN_LIST_FIELDS}
    item["backfilled"] = bool(item["backfilled"])
    item.update({
        "comments": r["comments"], "summary": r["summary"], "base_ref": r["base_ref"], "head_sha": r["head_sha"],
        "previous_sha": r["previous_sha"], "trigger": r["trigger"], "effort": r["effort"], "event": r["event"],
        "lines_changed": r["lines_changed"], "files_changed": r["files_changed"], "num_turns": r["num_turns"],
        "clickup_task": r["clickup_task"],
        "delivery": {"verdict": r["delivery_verdict"], "reason": r["delivery_reason"]} if r["delivery_verdict"] else None,
        "tokens": {k: r[k] for k in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_creation_tokens")},
    })
    findings = []
    for f in db.rows(conn, "SELECT * FROM v_finding_outcome WHERE run_id = ? ORDER BY id", (run_id,)):
        out = {k: f[k] for k in FINDING_FIELDS}
        for flag in ("code_changed", "mentioned_changed", "resolved", "final", "backfilled"):
            out[flag] = bool(out[flag])
        out["counterpoint"] = ({"argument": f["counter_argument"], "why_it_fails": f["counter_why_fails"]}
                               if f["counter_argument"] or f["counter_why_fails"] else None)
        findings.append(out)
    item["findings"] = findings
    return item


def memory_list(conn: sqlite3.Connection, repo: str | None = None, team: str | None = None, limit: int = 200) -> dict:
    where, params = ["1 = 1"], []
    if repo:
        where.append("repo = ?")
        params.append(repo)
    if team:
        where.append("team = ?")
        params.append(team)
    sql = f"""
        SELECT id, repo, team, source, rule, path, title, reason, created_at,
               COUNT(*) OVER (PARTITION BY repo, COALESCE(source, ''), COALESCE(rule, '')) AS count
        FROM dismissal_memory WHERE {' AND '.join(where)} ORDER BY created_at DESC LIMIT ?"""
    return {"memories": db.rows(conn, sql, params + [limit])}


def memory_for_prompt(conn: sqlite3.Connection, repo: str, paths: list[str], limit: int = 5) -> dict:
    """Até 5 memórias do repo das últimas 12 semanas, priorizando as que citam arquivos do PR."""
    marks = ", ".join("?" for _ in paths) or "NULL"
    rows = db.rows(conn, f"""
        SELECT source, rule, path, title, reason FROM dismissal_memory
        WHERE repo = ? AND created_at >= datetime('now', '-84 days')
        ORDER BY (path IN ({marks})) DESC, updated_at DESC LIMIT ?""", (repo, *paths, limit))
    return {"memories": rows}


def preflight(conn: sqlite3.Connection, team: str | None, budget: float | None) -> dict:
    spent = 0.0
    if team:
        spent = conn.execute(
            "SELECT COALESCE(SUM(cost_usd), 0) FROM runs WHERE team = ? AND date(created_at) = date('now')",
            (team,)).fetchone()[0] or 0.0
    budget_usd = _team_budget(conn, team)
    allowed = budget_usd is None or spent + (budget or 0) <= budget_usd
    return {"allowed": allowed, "reason": None if allowed else "orcamento",
            "spent_today_usd": round(spent, 4), "budget_usd": budget_usd}
