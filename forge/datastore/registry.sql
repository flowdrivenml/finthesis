-- FinThesis data registry, version 1. Three tables, no triggers.
-- This database is only an index. It can be deleted and rebuilt from the
-- dataset.json files, so nothing may exist only here.
PRAGMA user_version = 1;

CREATE TABLE datasets (
  kind        TEXT NOT NULL CHECK (kind IN ('raw', 'canonical', 'old')),
  name        TEXT NOT NULL,             -- binance/btcusdt-perp/trades
  version     INTEGER NOT NULL CHECK (version >= 1),
  type        TEXT NOT NULL,             -- trades, depth, bars, ...
  format      TEXT NOT NULL,             -- 'trades v1', or the source's own format for raw
  source      TEXT NOT NULL,             -- binance, bybit, my-recorder, ...
  markets     TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(markets)),
  location    TEXT NOT NULL,             -- folder that holds dataset.json
  start_time  INTEGER,                   -- UTC nanoseconds, NULL when unknown
  end_time    INTEGER,
  rows        INTEGER CHECK (rows >= 0), -- NULL when not counted
  bytes       INTEGER NOT NULL CHECK (bytes >= 0),
  state       TEXT NOT NULL CHECK (state IN ('ready', 'missing', 'changed')),
  adapter     TEXT,                      -- 'binance 0.1.0', canonical only
  made_from   TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(made_from)),
  terms       TEXT,                      -- link to the source's data terms
  created_at  TEXT NOT NULL,
  PRIMARY KEY (kind, name, version),
  CHECK (start_time IS NULL OR end_time IS NULL OR start_time <= end_time),
  CHECK (kind <> 'canonical' OR (adapter IS NOT NULL AND made_from <> '[]'))
) STRICT;

CREATE TABLE files (
  kind        TEXT NOT NULL,
  name        TEXT NOT NULL,
  version     INTEGER NOT NULL,
  path        TEXT NOT NULL,             -- inside the folder, or absolute when left in place
  fingerprint TEXT NOT NULL,             -- sha256 of the bytes
  bytes       INTEGER NOT NULL CHECK (bytes >= 0),
  rows        INTEGER CHECK (rows >= 0),
  start_time  INTEGER,
  end_time    INTEGER,
  PRIMARY KEY (kind, name, version, path),
  UNIQUE (kind, name, version, fingerprint),
  FOREIGN KEY (kind, name, version) REFERENCES datasets (kind, name, version)
    ON UPDATE CASCADE ON DELETE CASCADE
) STRICT;

-- One row for each period in which the details of a market did not change.
CREATE TABLE markets (
  id            TEXT NOT NULL,           -- binance/btcusdt-perp
  valid_from    INTEGER NOT NULL DEFAULT 0,
  valid_to      INTEGER,                 -- NULL means still valid
  symbol        TEXT NOT NULL,           -- exactly as the source writes it
  instrument    TEXT NOT NULL CHECK (instrument IN
    ('spot', 'perpetual', 'future', 'option', 'stock', 'etf', 'index', 'forex', 'other')),
  base          TEXT,
  quote         TEXT,
  settle        TEXT,
  tick_size     TEXT,                    -- exact decimals are stored as text
  size_step     TEXT,
  contract_size TEXT,
  expiry        INTEGER,
  strike        TEXT,
  option_type   TEXT CHECK (option_type IN ('call', 'put')),
  PRIMARY KEY (id, valid_from),
  CHECK (valid_to IS NULL OR valid_to > valid_from),
  CHECK (instrument = 'option' OR (strike IS NULL AND option_type IS NULL))
) STRICT;

CREATE INDEX datasets_by_type ON datasets (type, source);
CREATE INDEX files_by_fingerprint ON files (fingerprint);
