"""Cliente mínimo e só-leitura da API do GitHub (REST + GraphQL)."""

from __future__ import annotations

from typing import Any, Iterator

import httpx

THREADS_QUERY = """
query($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      reviewThreads(first: 100, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes { isResolved comments(first: 1) { nodes { databaseId } } }
      }
    }
  }
}
"""


class GitHub:
    def __init__(self, token: str, base_url: str = "https://api.github.com",
                 transport: httpx.BaseTransport | None = None):
        self._http = httpx.Client(
            base_url=base_url,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "org-review-hub",
            },
            timeout=30,
            transport=transport,
        )

    def close(self) -> None:
        self._http.close()

    def _get(self, url: str, **params: Any) -> httpx.Response:
        resp = self._http.get(url, params=params or None)
        resp.raise_for_status()
        return resp

    def _paginate(self, url: str, **params: Any) -> Iterator[dict]:
        resp = self._get(url, per_page=100, **params)
        while True:
            yield from resp.json()
            nxt = resp.links.get("next", {}).get("url")
            if not nxt:
                return
            resp = self._get(nxt)

    def get_pull(self, repo: str, number: int) -> dict:
        return self._get(f"/repos/{repo}/pulls/{number}").json()

    def pulls_updated_since(self, repo: str, since: str) -> Iterator[dict]:
        """PRs (abertos e fechados) atualizados depois de `since` (ISO 8601), do mais recente para o mais antigo."""
        for pull in self._paginate(f"/repos/{repo}/pulls", state="all", sort="updated", direction="desc"):
            if (pull.get("updated_at") or "") < since:
                return
            yield pull

    def review_comments(self, repo: str, number: int) -> list[dict]:
        """Comentários inline; cada um traz o resumo de reações (`reactions["+1"]`, `["-1"]`)."""
        return list(self._paginate(f"/repos/{repo}/pulls/{number}/comments"))

    def reviews(self, repo: str, number: int) -> list[dict]:
        return list(self._paginate(f"/repos/{repo}/pulls/{number}/reviews"))

    def compare(self, repo: str, base: str, head: str) -> list[dict] | None:
        """Arquivos alterados entre dois commits, com `patch`. None se a base sumiu (force push)."""
        resp = self._http.get(f"/repos/{repo}/compare/{base}...{head}")
        if resp.status_code in (404, 422):
            return None
        resp.raise_for_status()
        return resp.json().get("files") or []

    def thread_resolution(self, repo: str, number: int) -> dict[int, bool]:
        """id de cada comentário de thread -> thread resolvida?"""
        owner, name = repo.split("/", 1)
        out: dict[int, bool] = {}
        after = None
        while True:
            resp = self._http.post("/graphql", json={
                "query": THREADS_QUERY,
                "variables": {"owner": owner, "name": name, "number": number, "after": after},
            })
            resp.raise_for_status()
            body = resp.json()
            if body.get("errors"):
                raise RuntimeError(f"GraphQL: {body['errors']}")
            threads = body["data"]["repository"]["pullRequest"]["reviewThreads"]
            for node in threads["nodes"]:
                for comment in node["comments"]["nodes"]:
                    out[comment["databaseId"]] = node["isResolved"]
            if not threads["pageInfo"]["hasNextPage"]:
                return out
            after = threads["pageInfo"]["endCursor"]
