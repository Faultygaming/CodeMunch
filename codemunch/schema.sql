CREATE TABLE IF NOT EXISTS files (
    id         INTEGER PRIMARY KEY,
    path       TEXT UNIQUE NOT NULL,
    size       INTEGER NOT NULL,
    mtime_ns   INTEGER NOT NULL,
    sha256     TEXT NOT NULL,
    language   TEXT NOT NULL,
    indexed_at INTEGER NOT NULL,
    -- ok, or why the file has no symbols: parse_timeout, parse_failed;
    -- too_deep keeps the symbols above the nesting limit.
    status     TEXT NOT NULL DEFAULT 'ok',
    detail     TEXT
);

-- Files the walker kept but did not read (reason: too_big).
CREATE TABLE IF NOT EXISTS skipped_files (
    path     TEXT PRIMARY KEY,
    size     INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    reason   TEXT NOT NULL
);

-- path: names from the file's top level down, joined with '.'.
-- ordinal: 1 for the first symbol with this path in the file, then 2, ...
-- qualified: language prefix (Python module, Java package) plus path.
-- def_byte: where the definition starts, after decorators, attributes
-- and doc comments that start_byte includes.
CREATE TABLE IF NOT EXISTS symbols (
    id          INTEGER PRIMARY KEY,
    file_id     INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    path        TEXT NOT NULL,
    qualified   TEXT NOT NULL,
    ordinal     INTEGER NOT NULL,
    kind        TEXT NOT NULL,
    parent_id   INTEGER REFERENCES symbols(id),
    start_line  INTEGER NOT NULL,
    end_line    INTEGER NOT NULL,
    start_byte  INTEGER NOT NULL,
    end_byte    INTEGER NOT NULL,
    def_byte    INTEGER NOT NULL,
    signature   TEXT,
    docstring   TEXT
);

CREATE TABLE IF NOT EXISTS imports (
    id      INTEGER PRIMARY KEY,
    file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    module  TEXT NOT NULL,
    symbol  TEXT,
    alias   TEXT,
    line    INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_symbols_name      ON symbols(name);
CREATE INDEX IF NOT EXISTS idx_symbols_path      ON symbols(path);
CREATE INDEX IF NOT EXISTS idx_symbols_qualified ON symbols(qualified);
CREATE INDEX IF NOT EXISTS idx_symbols_file      ON symbols(file_id, path, ordinal);
-- Without it every cascaded symbol delete scans the table for children.
CREATE INDEX IF NOT EXISTS idx_symbols_parent    ON symbols(parent_id);
CREATE INDEX IF NOT EXISTS idx_imports_module    ON imports(module);
CREATE INDEX IF NOT EXISTS idx_imports_file      ON imports(file_id);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
