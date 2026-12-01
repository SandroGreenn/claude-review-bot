"""Funções puras dos sinais de feedback: marcador, mudança perto da linha, arquivo citado."""

from __future__ import annotations

import re

MARKER_RE = re.compile(r"<!--\s*org-review\s+(?P<attrs>[^>]*?)\s*-->")
ATTR_RE = re.compile(r"(\w+)=(\S+)")
HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
NEARBY_LINES = 3


def parse_markers(body: str | None) -> list[dict]:
    """Todos os marcadores de um texto (o corpo de um review pode ter vários itens gerais)."""
    out = []
    for m in MARKER_RE.finditer(body or ""):
        attrs = dict(ATTR_RE.findall(m.group("attrs")))
        if "run" in attrs and "id" in attrs:
            for key in ("rule",):
                if attrs.get(key) == "-":
                    attrs[key] = None
            out.append(attrs)
    return out


def head_markers(body: str | None) -> dict[str, str]:
    """Marcadores de cabeçalho do review (`run=<key> head=<sha>`, sem `id`): run_key -> head revisado."""
    out = {}
    for m in MARKER_RE.finditer(body or ""):
        attrs = dict(ATTR_RE.findall(m.group("attrs")))
        if "run" in attrs and "head" in attrs and "id" not in attrs:
            out[attrs["run"]] = attrs["head"]
    return out


PATH_PREFIX_RE = re.compile(r"^\s*[-*]?\s*`(?P<path>[^`:\s]+):(?P<line>\d+)`")


def path_prefix(body: str | None) -> tuple[str | None, int | None]:
    """Item geral que veio de um inline fora do diff começa com `path:linha`."""
    m = PATH_PREFIX_RE.match(body or "")
    return (m.group("path"), int(m.group("line"))) if m else (None, None)


def strip_markers(body: str | None) -> str:
    return MARKER_RE.sub("", body or "").strip()


def split_general_items(review_body: str | None) -> dict[str, str]:
    """Corpo do review -> {id do item geral: texto}. Cada item termina no próprio marcador."""
    items: dict[str, str] = {}
    start = 0
    text = review_body or ""
    for m in MARKER_RE.finditer(text):
        attrs = dict(ATTR_RE.findall(m.group("attrs")))
        chunk = text[start:m.start()].strip()
        if attrs.get("id"):
            # descarta cabeçalhos/títulos de seção que o publicador põe entre os itens
            lines = [ln for ln in chunk.splitlines() if not ln.lstrip().startswith("#")]
            items[attrs["id"]] = "\n".join(lines).strip()
        start = m.end()
    return items


def changed_old_lines(patch: str | None) -> list[int]:
    """Linhas do lado antigo que mudaram num patch unificado (removidas ou com inserção logo antes)."""
    changed: list[int] = []
    old = 0
    for raw in (patch or "").splitlines():
        hunk = HUNK_RE.match(raw)
        if hunk:
            old = int(hunk.group(1))
            continue
        if raw.startswith("-"):
            changed.append(old)
            old += 1
        elif raw.startswith("+"):
            changed.append(old)  # inserção entre old-1 e old
        elif raw.startswith("\\"):
            continue
        else:
            old += 1
    return changed


def changed_near(patch: str | None, line: int, distance: int = NEARBY_LINES) -> bool:
    return any(abs(changed - line) <= distance for changed in changed_old_lines(patch))


def mentioned_files_changed(changed_files: list[str], body: str | None, exclude: str | None = None) -> bool:
    """Algum arquivo alterado depois do review aparece citado no texto do comentário (mesma heurística do pr-reviewer)."""
    if not body:
        return False
    for path in changed_files:
        if exclude and path == exclude:
            continue
        name = path.rsplit("/", 1)[-1]
        stem = name.split(".", 1)[0]
        if len(stem) >= 4 and (name in body or re.search(rf"\b{re.escape(stem)}\b", body)):
            return True
    return False
