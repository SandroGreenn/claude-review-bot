#!/usr/bin/env python3
"""Publica o review no PR e envia o resultado ao hub (só stdlib).

Lê o plano (review_context.py plan), a saída estruturada do Claude e o arquivo de execução da action.
Valida cada comentário contra o diff do PR, barra segredo, neutraliza @menções, posta UM review e manda o
payload do contrato (seção 5) ao hub. Sem hub, o review é publicado do mesmo jeito.

  python3 publish.py --plan .review-context/.run/plan.json --run-key "org/repo#123#1" \\
      --output-file out.json --execution-file "$EXEC_FILE" [--hub-url URL]
  python3 publish.py --plan plan.json --run-key KEY --skip      # só reporta o skip ao hub
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import orgreview_lib as lib  # noqa: E402

NEAREST_LINES = 5
HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
SUGGESTION_RE = re.compile(r"```suggestion\b.*?```", re.S)
MENTION_RE = re.compile(r"(?<![\w`/.])@(?=[A-Za-z0-9])")
SECRET_PATTERNS = [
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
]
TIMING_LABELS = {
    "corrigir_agora": "⛔ Corrigir agora",
    "proxima_parte": "⏭️ Próxima parte",
    "oportunidade": "🏕️ Oportunidade",
    "debito_tecnico": "🧾 Débito técnico",
}
DELIVERY_LABELS = {"entrega": "entrega o que a tarefa pede", "parcial": "entrega parcial",
                   "diverge": "diverge da tarefa"}
SKIP_MESSAGES = {
    "ja_revisado": "Já revisado nesse commit.",
    "nada_novo": "Nada novo de código de produção desde o último review.",
    "sem_codigo_de_producao": "Esse PR só mexe em teste, lockfile ou asset.",
    "diff_grande": "Diff grande demais para o review automático.",
    "orcamento": "Orçamento diário de reviews do time atingido.",
    "base_fora_do_escopo": "A base deste PR não está no escopo do review automático.",
    "repo_nao_configurado": "Este repositório ainda não está no config do review.",
    "draft": "PR em draft: peça de novo quando estiver pronto.",
}
FAILED_MESSAGE = "Não consegui terminar o review: {reason}."


def log(message: str) -> None:
    print(f"[org-review] {message}", file=sys.stderr)


# --- Diff ----------------------------------------------------------------------------------


def commentable_lines(patch: str | None) -> dict[int, int]:
    """Linha do lado novo -> índice do hunk, para linhas adicionadas e de contexto."""
    lines: dict[int, int] = {}
    current, hunk = None, -1
    for raw in (patch or "").splitlines():
        match = HUNK_RE.match(raw)
        if match:
            current, hunk = int(match.group(1)), hunk + 1
            continue
        if current is None or raw.startswith("-") or raw.startswith("\\"):
            continue
        lines[current] = hunk
        current += 1
    return lines


def pr_lines(repo: str, pr: int, token: str | None) -> dict[str, dict[int, int]]:
    files = lib.gh_paginate(f"/repos/{repo}/pulls/{pr}/files", token)
    return {f["filename"]: commentable_lines(f.get("patch")) for f in files}


# --- Texto ---------------------------------------------------------------------------------


def neutralize(text: str) -> str:
    return MENTION_RE.sub("@​", text or "")


def find_secret(texts) -> bool:
    return any(p.search(t or "") for t in texts for p in SECRET_PATTERNS)


def _texts(output: dict):
    yield output.get("summary", "")
    yield (output.get("delivery") or {}).get("reason", "")
    for item in (output.get("comments") or []) + (output.get("general") or []):
        yield item.get("body", "")
        yield item.get("title", "")
        yield item.get("evidence", "")
        yield item.get("customer_impact", "")
        cp = item.get("counterpoint") or {}
        yield cp.get("argument", "")
        yield cp.get("why_it_fails", "")


# --- Classificação dos findings --------------------------------------------------------------


def place_findings(output: dict, diff: dict[str, dict[int, int]], ignore: list[str],
                   max_inline: int) -> list[dict]:
    """Decide onde cada finding vai: inline, general, report_only ou dropped; atribui as chaves."""
    placed: list[dict] = []
    for item in output.get("comments") or []:
        f = {**item, "kind": "inline", "general_prefix": None}
        path, line, start = item.get("path"), item.get("line"), item.get("start_line")
        lines = diff.get(path)
        if item.get("origin") == "pre_existente":
            f["kind"] = "report_only"
        elif lib.matches_any(path or "", ignore):
            f["kind"] = "dropped"
        elif lines and line in lines:
            if start is not None and not (start < line and all(
                    lines.get(n) == lines[line] for n in range(start, line + 1))):
                f["start_line"] = None
                f["body"] = SUGGESTION_RE.sub("", f["body"]).strip()
        elif lines:
            near = min((n for n in lines if abs(n - (line or 0)) <= NEAREST_LINES),
                       key=lambda n: abs(n - line), default=None)
            if near is None:
                f["kind"], f["general_prefix"] = "general", f"`{path}:{line}`"
            else:
                f["body"] = f"Sobre a linha {line}: " + SUGGESTION_RE.sub("", f["body"]).strip()
                f["line"], f["start_line"] = near, None
        else:
            f["kind"], f["general_prefix"] = "general", f"`{path}:{line}`"
        placed.append(f)
    for item in output.get("general") or []:
        kind = "report_only" if item.get("origin") == "pre_existente" else "general"
        placed.append({**item, "path": None, "line": None, "start_line": None, "kind": kind,
                       "general_prefix": None})

    inline = [f for f in placed if f["kind"] == "inline"]
    for f in inline[max_inline:]:  # teto de comentários inline: o excedente vai para o corpo
        f["kind"], f["general_prefix"] = "general", f"`{f['path']}:{f['line']}`"

    for f in placed:
        f["body"] = neutralize(f.get("body", ""))
    assign_keys(placed)
    return placed


def assign_keys(placed: list[dict]) -> None:
    counters = {"inline": "C", "general": "G", "report_only": "R", "dropped": "D"}
    seen = {k: 0 for k in counters}
    for f in placed:
        seen[f["kind"]] += 1
        f["key"] = f"{counters[f['kind']]}{seen[f['kind']]}"


def finding_marker(f: dict, run_key: str, team: str) -> str:
    return lib.marker(run_key, f["key"], f["severity"], f["timing"], f["source"], f.get("rule"), team)


def inline_payload(f: dict, run_key: str, team: str) -> dict:
    comment = {"path": f["path"], "line": f["line"], "side": "RIGHT",
               "body": f"{f['body']}\n\n{finding_marker(f, run_key, team)}"}
    if f.get("start_line"):
        comment.update(start_line=f["start_line"], start_side="RIGHT")
    return comment


def build_body(plan: dict, output: dict, placed: list[dict], run_key: str) -> str:
    team = plan["team"]
    visible = [f for f in placed if f["kind"] in ("inline", "general")]
    out = []
    summary = neutralize(output.get("summary", "")).strip()
    if not visible:
        out.append("Tudo certo por aqui 👍")
    elif summary:
        out.append(summary)
    delivery = output.get("delivery") or {}
    if delivery.get("verdict") in DELIVERY_LABELS:
        out.append(f"📋 Tarefa: {DELIVERY_LABELS[delivery['verdict']]}. {neutralize(delivery.get('reason', ''))}")
    for timing, label in TIMING_LABELS.items():
        group = [f for f in visible if f.get("timing") == timing]
        if not group:
            continue
        out.append(f"### {label}")
        items = []
        for f in group:
            if f["kind"] == "inline":
                items.append(f"- **{neutralize(f['title'])}** · `{f['path']}:{f['line']}`")
            else:
                prefix = f"{f['general_prefix']} — " if f.get("general_prefix") else ""
                items.append(f"- **{neutralize(f['title'])}**: {prefix}{f['body']} {finding_marker(f, run_key, team)}")
        out.append("\n".join(items))
    tier = plan.get("tier") or {}
    out.append(f"<sub>org-review · {plan.get('review_mode')} · {tier.get('model')} · "
               f"{'re-review' if plan.get('mode') == 'incremental' else 'review completo'}</sub>")
    out.append(lib.review_marker(run_key, plan["head_sha"]))
    return "\n\n".join(out)


# --- Métricas e hub ----------------------------------------------------------------------------


def read_metrics(path: str | None) -> dict:
    if not path or not os.path.exists(path):
        return {}
    try:
        messages = json.loads(Path(path).read_text())
        result = next(m for m in reversed(messages) if isinstance(m, dict) and m.get("type") == "result")
    except Exception as err:
        log(f"sem métricas de execução ({err})")
        return {}
    usage = result.get("usage") or {}
    return {
        "cost_usd": result.get("total_cost_usd"), "duration_ms": result.get("duration_ms"),
        "num_turns": result.get("num_turns"), "input_tokens": usage.get("input_tokens"),
        "output_tokens": usage.get("output_tokens"), "cache_read_tokens": usage.get("cache_read_input_tokens"),
        "cache_creation_tokens": usage.get("cache_creation_input_tokens"),
    }


def build_payload(plan: dict, run_key: str, status: str, *, skip_reason=None, metrics=None, review=None,
                  event=None, output=None, placed=None) -> dict:
    tier = plan.get("tier") or {}
    output = output or {}
    return {
        "run_key": run_key, "repo": plan["repo"], "pr_number": plan["pr_number"],
        "pr_title": plan.get("pr_title"), "pr_author": plan.get("pr_author"),
        "base_ref": plan.get("base_ref"), "head_sha": plan.get("head_sha"), "previous_sha": plan.get("previous_sha"),
        "team": plan.get("team"), "trigger": plan.get("trigger", "auto"), "mode": plan.get("mode", "full"),
        "status": status, "skip_reason": skip_reason,
        "tier": tier.get("name"), "model": tier.get("model"), "effort": tier.get("effort"),
        "lines_changed": plan.get("lines_changed"), "files_changed": plan.get("files_changed"),
        "metrics": metrics or {},
        "review_id": (review or {}).get("id"), "review_url": (review or {}).get("html_url"), "event": event,
        "summary": output.get("summary"), "delivery": output.get("delivery"),
        "clickup_task": plan.get("clickup_task"),
        "findings": [
            {"key": f["key"], "kind": f["kind"], "path": f.get("path"), "line": f.get("line"),
             "start_line": f.get("start_line"), "severity": f.get("severity"), "timing": f.get("timing"),
             "origin": f.get("origin"), "source": f.get("source"), "title": f.get("title"),
             "rule": f.get("rule"), "body": f.get("body"), "evidence": f.get("evidence"),
             "customer_impact": f.get("customer_impact"), "counterpoint": f.get("counterpoint"),
             "comment_id": f.get("comment_id")}
            for f in (placed or [])
        ],
    }


def send_to_hub(hub_url: str | None, payload: dict) -> None:
    if not hub_url:
        return
    try:
        lib.http_json("POST", f"{hub_url.rstrip('/')}/v1/runs",
                      {"Authorization": f"Bearer {os.environ.get('HUB_TOKEN', '')}"}, payload, timeout=15)
        log("métricas enviadas ao hub")
    except Exception as err:  # o hub nunca derruba o review
        log(f"aviso: falha ao enviar ao hub ({err})")


def notify(plan: dict, token: str | None, text: str) -> None:
    """Resposta curta no PR, só quando alguém pediu com /review."""
    if plan.get("trigger") != "comando" or not token:
        return
    try:
        lib.gh("POST", f"/repos/{plan['repo']}/issues/{plan['pr_number']}/comments", token, {"body": text})
    except Exception as err:
        log(f"não consegui responder no PR ({err})")


# --- Publicação ---------------------------------------------------------------------------------


def post_review(plan: dict, output: dict, placed: list[dict], run_key: str, token: str | None) -> tuple[dict, str]:
    repo, pr, team = plan["repo"], plan["pr_number"], plan["team"]
    visible = [f for f in placed if f["kind"] in ("inline", "general")]
    approve = (plan.get("auto_approve") and not visible
               and (plan.get("pr_author") or "").lower() != (plan.get("bot_login") or "").lower())
    event = "APPROVE" if approve else "COMMENT"

    def attempt(evt: str, with_inline: bool) -> dict:
        comments = [inline_payload(f, run_key, team) for f in placed if f["kind"] == "inline"] if with_inline else []
        body = build_body(plan, output, placed, run_key)
        return lib.gh("POST", f"/repos/{repo}/pulls/{pr}/reviews", token,
                      {"commit_id": plan["head_sha"], "body": body, "event": evt, "comments": comments})

    try:
        return attempt(event, True), event
    except lib.HttpError as err:
        if err.status != 422:
            raise
        log(f"GitHub recusou o review ({err}); reenviando tudo no corpo, sem inline")
    for f in placed:
        if f["kind"] == "inline":
            f["kind"], f["general_prefix"] = "general", f"`{f['path']}:{f['line']}`"
    assign_keys(placed)
    try:
        return attempt(event, False), event
    except lib.HttpError as err:
        if err.status != 422 or event == "COMMENT":
            raise
        log("APPROVE recusado; publicando como COMMENT")
        return attempt("COMMENT", False), "COMMENT"


def link_comment_ids(plan: dict, review: dict, placed: list[dict], token: str | None) -> None:
    for f in placed:
        if f["kind"] == "general":
            f["comment_id"] = review.get("id")
    if not any(f["kind"] == "inline" for f in placed):
        return
    try:
        comments = lib.gh_paginate(
            f"/repos/{plan['repo']}/pulls/{plan['pr_number']}/reviews/{review['id']}/comments", token)
    except Exception as err:
        log(f"não li os ids dos comentários ({err}); o hub liga pelos marcadores")
        return
    by_key = {}
    for c in comments:
        meta = lib.parse_marker(c.get("body") or "")
        if meta and meta.get("id"):
            by_key[meta["id"]] = c.get("id")
    for f in placed:
        if f["kind"] == "inline":
            f["comment_id"] = by_key.get(f["key"])


def load_output(args) -> dict | None:
    raw = None
    if args.output_file and os.path.exists(args.output_file):
        raw = Path(args.output_file).read_text()
    elif os.environ.get("STRUCTURED_OUTPUT"):
        raw = os.environ["STRUCTURED_OUTPUT"]
    if not raw or not raw.strip():
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) and "comments" in data and "general" in data else None


def run(args) -> int:
    plan = json.loads(Path(args.plan).read_text())
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    hub_url = args.hub_url or os.environ.get("HUB_URL") or None
    run_key = args.run_key

    if args.skip or not plan.get("run"):
        reason = plan.get("skip_reason") or "desconhecido"
        notify(plan, token, SKIP_MESSAGES.get(reason, f"Review pulado: {reason}."))
        send_to_hub(hub_url, build_payload(plan, run_key, "skipped", skip_reason=reason))
        return 0

    metrics = read_metrics(args.execution_file)
    output = load_output(args)
    if output is None or args.conclusion == "failure":
        why = "a execução falhou" if args.conclusion == "failure" else "a resposta veio sem o JSON do review"
        log(f"review falhou: {why}")
        notify(plan, token, FAILED_MESSAGE.format(reason=why))
        send_to_hub(hub_url, build_payload(plan, run_key, "failed", metrics=metrics, output=output))
        return 0

    if find_secret(_texts(output)):
        log("possível segredo na saída do review: nada foi publicado")
        notify(plan, token, FAILED_MESSAGE.format(reason="a saída tinha um possível segredo"))
        send_to_hub(hub_url, build_payload(plan, run_key, "failed", metrics=metrics))
        return 0

    diff = pr_lines(plan["repo"], plan["pr_number"], token)
    placed = place_findings(output, diff, plan.get("ignore_globs", []), plan.get("max_inline_comments", 25))
    try:
        review, event = post_review(plan, output, placed, run_key, token)
    except Exception as err:
        log(f"falha ao publicar o review: {err}")
        send_to_hub(hub_url, build_payload(plan, run_key, "failed", metrics=metrics, output=output, placed=placed))
        return 1
    link_comment_ids(plan, review, placed, token)
    log(f"review publicado: {review.get('html_url')} ({event})")
    send_to_hub(hub_url, build_payload(plan, run_key, "posted", metrics=metrics, review=review, event=event,
                                       output=output, placed=placed))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--run-key", required=True)
    parser.add_argument("--output-file", default=None, help="saída estruturada (padrão: env STRUCTURED_OUTPUT)")
    parser.add_argument("--execution-file", default=None)
    parser.add_argument("--conclusion", default="success")
    parser.add_argument("--hub-url", default=None)
    parser.add_argument("--skip", action="store_true", help="só reporta o skip do plano ao hub")
    return run(parser.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
