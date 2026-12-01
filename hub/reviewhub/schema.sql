-- Banco do hub (SQLite em modo WAL). Idempotente: roda a cada start da API e do coletor.
-- Formatos de entrada e regras de desfecho: docs/contrato.md.

-- Uma execução do workflow de review (inclusive skip e falha).
CREATE TABLE IF NOT EXISTS runs (
    id                    INTEGER PRIMARY KEY,
    run_key               TEXT    NOT NULL UNIQUE,      -- "<owner/repo>#<run_id>#<attempt>"
    repo                  TEXT    NOT NULL,
    pr_number             INTEGER NOT NULL,
    pr_title              TEXT,
    pr_author             TEXT,
    base_ref              TEXT,
    head_sha              TEXT,
    previous_sha          TEXT,
    team                  TEXT,
    trigger               TEXT,                         -- auto | comando
    mode                  TEXT,                         -- full | incremental
    status                TEXT    NOT NULL,             -- posted | skipped | failed
    skip_reason           TEXT,
    tier                  TEXT,
    model                 TEXT,
    effort                TEXT,
    lines_changed         INTEGER,
    files_changed         INTEGER,
    cost_usd              REAL,
    duration_ms           INTEGER,
    num_turns             INTEGER,
    input_tokens          INTEGER,
    output_tokens         INTEGER,
    cache_read_tokens     INTEGER,
    cache_creation_tokens INTEGER,
    review_id             INTEGER,
    review_url            TEXT,
    event                 TEXT,                         -- COMMENT | APPROVE
    summary               TEXT,
    delivery_verdict      TEXT,                         -- entrega | parcial | diverge | sem_tarefa
    delivery_reason       TEXT,
    clickup_task          TEXT,
    backfilled            INTEGER NOT NULL DEFAULT 0,   -- 1 = reconstruído dos marcadores (ingestão não chegou)
    created_at            TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_runs_pr      ON runs (repo, pr_number);
CREATE INDEX IF NOT EXISTS idx_runs_created ON runs (created_at);
CREATE INDEX IF NOT EXISTS idx_runs_team    ON runs (team);

-- Cada achado do review, publicado ou não, com os sinais de feedback coletados depois.
CREATE TABLE IF NOT EXISTS findings (
    id                  INTEGER PRIMARY KEY,
    run_id              INTEGER NOT NULL REFERENCES runs (id) ON DELETE CASCADE,
    key                 TEXT    NOT NULL,               -- C1, G1...
    kind                TEXT    NOT NULL,               -- inline | general | report_only | dropped
    path                TEXT,
    line                INTEGER,
    start_line          INTEGER,
    severity            TEXT,                           -- BLOQUEIA | AJUSTA
    timing              TEXT,                           -- corrigir_agora | proxima_parte | oportunidade | debito_tecnico
    origin              TEXT,                           -- introduzido | pre_existente
    source              TEXT,                           -- lente: negocio, seguranca, ...
    title               TEXT,
    rule                TEXT,
    body                TEXT,
    evidence            TEXT,
    customer_impact     TEXT,
    counter_argument    TEXT,
    counter_why_fails   TEXT,
    comment_id          INTEGER,
    comment_url         TEXT,
    code_changed        INTEGER NOT NULL DEFAULT 0,
    mentioned_changed   INTEGER NOT NULL DEFAULT 0,
    reply_author        TEXT,
    reply_text          TEXT,
    reply_verdict       TEXT,                           -- accepted | contested | neutral
    reply_reason        TEXT,
    reply_classified    TEXT,                           -- texto que já foi classificado (evita reclassificar)
    thumbs_up           INTEGER NOT NULL DEFAULT 0,
    thumbs_down         INTEGER NOT NULL DEFAULT 0,
    resolved            INTEGER NOT NULL DEFAULT 0,
    final               INTEGER NOT NULL DEFAULT 0,
    checked_at          TEXT,
    backfilled          INTEGER NOT NULL DEFAULT 0,
    UNIQUE (run_id, key)
);
CREATE INDEX IF NOT EXISTS idx_findings_comment ON findings (comment_id);
CREATE INDEX IF NOT EXISTS idx_findings_open    ON findings (final, kind);

CREATE TABLE IF NOT EXISTS pull_requests (
    repo            TEXT    NOT NULL,
    pr_number       INTEGER NOT NULL,
    state           TEXT    NOT NULL DEFAULT 'open',    -- open | closed | merged
    head_sha        TEXT,
    merged_at       TEXT,
    closed_at       TEXT,
    last_checked_at TEXT,
    PRIMARY KEY (repo, pr_number)
);

-- Até onde o coletor já varreu PRs atualizados de cada repo (descoberta para o backfill).
CREATE TABLE IF NOT EXISTS collector_cursors (
    repo  TEXT PRIMARY KEY,
    since TEXT NOT NULL
);

-- Custo faturado pela Anthropic (Usage & Cost API), por dia e modelo, do workspace de review.
CREATE TABLE IF NOT EXISTS anthropic_daily_cost (
    day          TEXT NOT NULL,
    workspace_id TEXT NOT NULL,
    model        TEXT NOT NULL,
    amount_usd   REAL NOT NULL,
    list_usd     REAL,
    requests     INTEGER,
    synced_at    TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (day, workspace_id, model)
);

-- Espelho do repo de contexto (config.toml + regras), atualizado pelo context_sync.
CREATE TABLE IF NOT EXISTS context_meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS context_teams (
    id               TEXT PRIMARY KEY,
    name             TEXT NOT NULL,
    daily_budget_usd REAL,
    trigger          TEXT,
    auto_approve     INTEGER
);
CREATE TABLE IF NOT EXISTS context_repos (
    name          TEXT PRIMARY KEY,                    -- owner/repo
    team          TEXT,
    base_branches TEXT NOT NULL DEFAULT '[]',          -- JSON
    pci           INTEGER NOT NULL DEFAULT 0,
    docs_paths    TEXT NOT NULL DEFAULT '[]'           -- JSON
);
CREATE TABLE IF NOT EXISTS context_rules (
    id        TEXT PRIMARY KEY,                        -- global/<nome> | <team>/<nome>
    scope     TEXT NOT NULL,                           -- global | <team-id>
    title     TEXT NOT NULL,
    severity  TEXT,
    repos     TEXT NOT NULL DEFAULT '[]',              -- JSON
    paths     TEXT NOT NULL DEFAULT '[]',              -- JSON
    reference TEXT,
    active    INTEGER NOT NULL DEFAULT 1,
    file_path TEXT NOT NULL,                           -- relativo à raiz do repo de contexto
    body      TEXT
);

-- Memória de descartes: o time contestou um comentário e o motivo volta no prompt como dado.
CREATE TABLE IF NOT EXISTS dismissal_memory (
    id         INTEGER PRIMARY KEY,
    repo       TEXT    NOT NULL,
    team       TEXT,
    source     TEXT,
    rule       TEXT,
    path       TEXT,
    title      TEXT,
    reason     TEXT    NOT NULL,
    finding_id INTEGER UNIQUE REFERENCES findings (id) ON DELETE SET NULL,
    created_at TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_memory_repo ON dismissal_memory (repo, created_at);

-- Desfecho de cada finding (docs/contrato.md, seção 7).
DROP VIEW IF EXISTS v_finding_outcome;
CREATE VIEW v_finding_outcome AS
SELECT
    f.*,
    r.repo, r.pr_number, r.pr_title, r.pr_author, r.team, r.model, r.tier, r.review_url,
    r.created_at                                     AS run_created_at,
    date(r.created_at)                               AS run_day,
    date(r.created_at, 'weekday 0', '-6 days')       AS run_week,
    CASE
        WHEN f.kind NOT IN ('inline', 'general')                                         THEN 'not_posted'
        WHEN f.code_changed = 1 OR f.mentioned_changed = 1
             OR f.reply_verdict = 'accepted' OR f.thumbs_up > f.thumbs_down              THEN 'useful'
        WHEN f.reply_verdict = 'contested' OR f.thumbs_down > f.thumbs_up                THEN 'rejected'
        WHEN f.final = 1                                                                 THEN 'ignored'
        ELSE 'pending'
    END AS outcome
FROM findings f
JOIN runs r ON r.id = f.run_id;
