-- Schema do banco de métricas de review (SQLite, modo WAL).
-- Idempotente: pode rodar a cada start da API/coletor.

-- Uma execução do workflow de review em um PR (um push = uma execução).
CREATE TABLE IF NOT EXISTS review_runs (
    id                    INTEGER PRIMARY KEY,
    run_key               TEXT    NOT NULL UNIQUE,   -- "<owner/repo>#<run_id>#<attempt>"
    repo                  TEXT    NOT NULL,
    pr_number             INTEGER NOT NULL,
    head_sha              TEXT    NOT NULL,
    pr_author             TEXT,
    pr_title              TEXT,
    base_ref              TEXT,
    additions             INTEGER,
    deletions             INTEGER,
    changed_files         INTEGER,
    model                 TEXT,
    conclusion            TEXT,                      -- success | failure (saída da action)
    summary               TEXT,
    risk                  TEXT,                      -- low | medium | high
    cost_usd              REAL,
    duration_ms           INTEGER,
    num_turns             INTEGER,
    input_tokens          INTEGER,
    output_tokens         INTEGER,
    cache_read_tokens     INTEGER,
    cache_creation_tokens INTEGER,
    is_error              INTEGER,
    created_at            TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_runs_pr      ON review_runs (repo, pr_number);
CREATE INDEX IF NOT EXISTS idx_runs_created ON review_runs (created_at);

-- Cada problema que o Claude encontrou, comentado no PR ou não (abaixo do limiar de confiança).
CREATE TABLE IF NOT EXISTS findings (
    id            INTEGER PRIMARY KEY,
    run_id        INTEGER NOT NULL REFERENCES review_runs (id) ON DELETE CASCADE,
    finding_key   TEXT    NOT NULL,                  -- F1, F2... (único dentro da execução)
    path          TEXT    NOT NULL,
    line          INTEGER,
    category      TEXT    NOT NULL,
    severity      TEXT    NOT NULL,
    confidence    REAL    NOT NULL,
    title         TEXT    NOT NULL,
    commented     INTEGER NOT NULL DEFAULT 0,        -- 1 = virou comentário inline no PR
    learning_refs TEXT    NOT NULL DEFAULT '[]',     -- JSON: arquivos de learnings que embasaram o finding
    UNIQUE (run_id, finding_key)
);
CREATE INDEX IF NOT EXISTS idx_findings_category ON findings (category);

-- Feedback humano coletado da API do GitHub pelo coletor agendado.
CREATE TABLE IF NOT EXISTS finding_feedback (
    finding_id      INTEGER PRIMARY KEY REFERENCES findings (id) ON DELETE CASCADE,
    comment_id      INTEGER NOT NULL,
    comment_url     TEXT,
    thumbs_up       INTEGER NOT NULL DEFAULT 0,
    thumbs_down     INTEGER NOT NULL DEFAULT 0,
    human_replies   INTEGER NOT NULL DEFAULT 0,
    is_resolved     INTEGER NOT NULL DEFAULT 0,
    is_outdated     INTEGER NOT NULL DEFAULT 0,      -- o código naquele ponto mudou depois do comentário
    last_checked_at TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS pull_requests (
    repo            TEXT    NOT NULL,
    pr_number       INTEGER NOT NULL,
    state           TEXT    NOT NULL DEFAULT 'open', -- open | closed | merged
    merged_at       TEXT,
    closed_at       TEXT,
    last_checked_at TEXT,
    PRIMARY KEY (repo, pr_number)
);

-- Custo real faturado pela Anthropic (Usage & Cost API), por dia e modelo, do workspace de review.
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

-- Resultado de cada finding segundo a heurística (ver docs/metricas.md):
--   not_posted : ficou abaixo do limiar e não foi comentado
--   accepted   : 👍 ou o código naquele ponto foi alterado depois do comentário
--   rejected   : 👎
--   dismissed  : thread resolvida sem alteração no código
--   pending    : PR ainda aberto e sem sinal
--   ignored    : PR fechado/mergeado sem nenhum sinal
DROP VIEW IF EXISTS v_finding_outcome;
CREATE VIEW v_finding_outcome AS
SELECT
    f.id AS finding_id,
    r.repo,
    r.pr_number,
    r.pr_author,
    r.model,
    date(r.created_at)                       AS run_day,
    strftime('%Y-W%W', r.created_at)         AS run_week,
    f.path, f.line, f.category, f.severity, f.confidence, f.title, f.commented, f.learning_refs,
    fb.comment_url, fb.thumbs_up, fb.thumbs_down, fb.human_replies, fb.is_resolved, fb.is_outdated,
    p.state AS pr_state,
    CASE
        WHEN f.commented = 0                         THEN 'not_posted'
        WHEN fb.thumbs_down > 0                      THEN 'rejected'
        WHEN fb.thumbs_up > 0 OR fb.is_outdated = 1  THEN 'accepted'
        WHEN fb.is_resolved = 1                      THEN 'dismissed'
        WHEN p.state IS NULL OR p.state = 'open'     THEN 'pending'
        ELSE 'ignored'
    END AS outcome
FROM findings f
JOIN review_runs r          ON r.id = f.run_id
LEFT JOIN finding_feedback fb ON fb.finding_id = f.id
LEFT JOIN pull_requests p   ON p.repo = r.repo AND p.pr_number = r.pr_number;

-- Precisão semanal por repo: aceitos / (comentados com desfecho conhecido).
DROP VIEW IF EXISTS v_precision_weekly;
CREATE VIEW v_precision_weekly AS
SELECT
    run_week,
    repo,
    SUM(outcome = 'accepted')                                          AS accepted,
    SUM(outcome = 'rejected')                                          AS rejected,
    SUM(outcome = 'dismissed')                                         AS dismissed,
    SUM(outcome = 'ignored')                                           AS ignored,
    SUM(outcome = 'pending')                                           AS pending,
    SUM(outcome = 'not_posted')                                        AS not_posted,
    ROUND(1.0 * SUM(outcome = 'accepted')
        / NULLIF(SUM(outcome IN ('accepted', 'rejected', 'dismissed', 'ignored')), 0), 3) AS precision
FROM v_finding_outcome
GROUP BY run_week, repo;

-- Custo e volume por PR.
DROP VIEW IF EXISTS v_pr_cost;
CREATE VIEW v_pr_cost AS
SELECT
    r.repo,
    r.pr_number,
    MAX(r.pr_title)            AS pr_title,
    COUNT(*)                   AS runs,
    ROUND(SUM(r.cost_usd), 4)  AS cost_usd,
    SUM(r.duration_ms) / 1000  AS total_seconds,
    MAX(r.additions + r.deletions) AS lines_changed,
    (SELECT COUNT(*) FROM findings f JOIN review_runs r2 ON r2.id = f.run_id
      WHERE r2.repo = r.repo AND r2.pr_number = r.pr_number AND f.commented = 1) AS comments_posted
FROM review_runs r
GROUP BY r.repo, r.pr_number;
