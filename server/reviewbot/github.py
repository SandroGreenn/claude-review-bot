"""Cliente mínimo da API do GitHub (REST + GraphQL), só leitura."""

from __future__ import annotations

from typing import Any, Iterator

import httpx

THREADS_QUERY = """
query($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      reviewThreads(first: 100, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes {
          isResolved
          isOutdated
          comments(first: 1) { nodes { databaseId } }
        }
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
                "User-Agent": "claude-review-bot-collector",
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

    def review_comments(self, repo: str, number: int) -> Iterator[dict]:
        """Comentários inline do PR; cada um já traz o resumo de reações (`reactions["+1"]`, `["-1"]`)."""
        return self._paginate(f"/repos/{repo}/pulls/{number}/comments")

    def review_threads(self, repo: str, number: int) -> dict[int, dict]:
        """Mapeia o id do primeiro comentário de cada thread -> {isResolved, isOutdated}."""
        owner, name = repo.split("/", 1)
        out: dict[int, dict] = {}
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
                first = node["comments"]["nodes"]
                if first:
                    out[first[0]["databaseId"]] = {
                        "isResolved": node["isResolved"],
                        "isOutdated": node["isOutdated"],
                    }
            if not threads["pageInfo"]["hasNextPage"]:
                return out
            after = threads["pageInfo"]["endCursor"]
