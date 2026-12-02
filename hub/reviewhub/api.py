"""API do hub.

/v1/*   CI (ingestão, preflight, memória)  -> Bearer INGEST_TOKEN
/api/*  painel                              -> usuário em X-Forwarded-User (oauth2-proxy na frente)
/       arquivos estáticos do painel (hub/web)
"""

from __future__ import annotations

import hmac
import logging
import os
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, status
from fastapi.staticfiles import StaticFiles

from . import context_sync, db, insights
from .models import RunIn, save_run

log = logging.getLogger("reviewhub.api")

DEFAULT_WEB_DIR = Path(__file__).resolve().parent.parent / "web"
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
                               "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}


def create_app(db_file: str | None = None, ingest_token: str | None = None, web_dir: str | Path | None = None,
               allow_anonymous: bool | None = None, sync_on_start: bool = True) -> FastAPI:
    token = ingest_token or os.environ.get("INGEST_TOKEN")
    if not token:
        raise RuntimeError("INGEST_TOKEN não configurado")
    if allow_anonymous is None:
        allow_anonymous = os.environ.get("PANEL_ALLOW_ANONYMOUS") == "1"
    path = db_file or db.db_path()
    conn0 = db.connect(path)
    db.init(conn0)
    if sync_on_start and os.environ.get("CONTEXT_DIR"):
        try:
            context_sync.sync(conn0, pull=False)  # só relê o checkout existente; quem faz pull é o coletor
        except Exception:
            log.exception("falha ao ler o repo de contexto no start")
    conn0.close()

    app = FastAPI(title="org-review hub", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        for k, v in SECURITY_HEADERS.items():
            response.headers.setdefault(k, v)
        if request.url.path.startswith(("/api/", "/v1/")):
            response.headers["Cache-Control"] = "no-store"
        return response

    def conn_dep():
        conn = db.connect(path)
        try:
            yield conn
        finally:
            conn.close()

    def bearer(authorization: str = Header(default="")) -> None:
        scheme, _, given = authorization.partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(given.encode(), token.encode()):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "token inválido")

    def panel_user(x_forwarded_user: str | None = Header(default=None)) -> str | None:
        if not x_forwarded_user and not allow_anonymous:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "login necessário")
        return x_forwarded_user

    @app.get("/healthz")
    def healthz(conn=Depends(conn_dep)):
        conn.execute("SELECT 1").fetchone()
        return {"ok": True}

    # ---------------------------------------------------------------- CI
    @app.post("/v1/runs", status_code=status.HTTP_201_CREATED, dependencies=[Depends(bearer)])
    def ingest(run: RunIn, conn=Depends(conn_dep)):
        run_id, n = save_run(conn, run)
        return {"run_id": run_id, "findings": n}

    @app.get("/v1/preflight", dependencies=[Depends(bearer)])
    def preflight(repo: str | None = None, team: str | None = None, pr: int | None = None,
                  budget: float | None = None, conn=Depends(conn_dep)):
        if not team and repo:
            row = conn.execute("SELECT team FROM context_repos WHERE name = ?", (repo,)).fetchone()
            team = row["team"] if row else None
        return insights.preflight(conn, team, budget)

    @app.get("/v1/memory", dependencies=[Depends(bearer)])
    def memory_v1(repo: str, paths: str = "", conn=Depends(conn_dep)):
        return insights.memory_for_prompt(conn, repo, [p.strip() for p in paths.split(",") if p.strip()][:50])

    # ---------------------------------------------------------------- painel
    Period = dict(team=Query(default=None), start=Query(default=None), end=Query(default=None))

    @app.get("/api/meta")
    def api_meta(user=Depends(panel_user), conn=Depends(conn_dep)):
        return insights.meta(conn, user)

    @app.get("/api/overview", dependencies=[Depends(panel_user)])
    def api_overview(team: str | None = Period["team"], start: str | None = Period["start"],
                     end: str | None = Period["end"], conn=Depends(conn_dep)):
        return insights.overview(conn, team, start, end)

    @app.get("/api/quality", dependencies=[Depends(panel_user)])
    def api_quality(team: str | None = Period["team"], start: str | None = Period["start"],
                    end: str | None = Period["end"], conn=Depends(conn_dep)):
        return insights.quality(conn, team, start, end)

    @app.get("/api/devs", dependencies=[Depends(panel_user)])
    def api_devs(team: str | None = Period["team"], start: str | None = Period["start"],
                 end: str | None = Period["end"], conn=Depends(conn_dep)):
        return insights.devs(conn, team, start, end)

    @app.get("/api/devs/{login}", dependencies=[Depends(panel_user)])
    def api_dev(login: str, team: str | None = Period["team"], start: str | None = Period["start"],
                end: str | None = Period["end"], conn=Depends(conn_dep)):
        return insights.dev_detail(conn, login, team, start, end)

    @app.get("/api/usage", dependencies=[Depends(panel_user)])
    def api_usage(team: str | None = Period["team"], start: str | None = Period["start"],
                  end: str | None = Period["end"], conn=Depends(conn_dep)):
        return insights.usage(conn, team, start, end)

    @app.get("/api/rules", dependencies=[Depends(panel_user)])
    def api_rules(team: str | None = Period["team"], start: str | None = Period["start"],
                  end: str | None = Period["end"], conn=Depends(conn_dep)):
        return insights.rules(conn, team, start, end)

    @app.get("/api/runs", dependencies=[Depends(panel_user)])
    def api_runs(team: str | None = None, repo: str | None = None, status: str | None = None,
                 limit: int = 50, start: str | None = None, end: str | None = None, conn=Depends(conn_dep)):
        return insights.runs(conn, team, repo, status, limit, start, end)

    @app.get("/api/runs/{run_id}", dependencies=[Depends(panel_user)])
    def api_run(run_id: int, conn=Depends(conn_dep)):
        detail = insights.run_detail(conn, run_id)
        if detail is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "execução não encontrada")
        return detail

    @app.get("/api/memory", dependencies=[Depends(panel_user)])
    def api_memory(repo: str | None = None, team: str | None = None, conn=Depends(conn_dep)):
        return insights.memory_list(conn, repo, team)

    # ---------------------------------------------------------------- estáticos (por último)
    web = Path(web_dir or os.environ.get("REVIEWHUB_WEB_DIR") or DEFAULT_WEB_DIR)
    if web.is_dir():
        app.mount("/", StaticFiles(directory=str(web), html=True), name="web")
    else:
        log.warning("diretório do painel não encontrado: %s", web)

    return app


def app_factory() -> FastAPI:  # uvicorn --factory reviewhub.api:app_factory
    return create_app()
