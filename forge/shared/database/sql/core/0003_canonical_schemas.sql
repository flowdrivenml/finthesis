-- Registry support for user-defined canonical event schemas and generic
-- custom canonical publications.
--
-- Existing trade/L2 tables, constraints and identifiers are unchanged. Custom
-- canonical observations use one stable generic data category ('custom')
-- combined with a registered canonical schema identity, version and
-- fingerprint. Physical event columns live in Parquet; SQLite stores schema
-- definitions, identity, relationships and discovery metadata.

CREATE TABLE canonical_schemas (
    id                  TEXT NOT NULL CHECK (id REGEXP '^[a-z][a-z0-9_]{0,63}$'),
    version             INT NOT NULL CHECK (typeof(version) = 'integer' AND version >= 1),
    fingerprint         TEXT NOT NULL CHECK (fingerprint REGEXP '^[0-9a-f]{64}$'),
    document_version    INT NOT NULL CHECK (document_version = 1),
    description         TEXT CHECK (description IS NULL OR length(description) <= 1024),
    definition          TEXT NOT NULL CHECK (trim(definition) <> '' AND length(definition) <= 262144),
    definition_sha256   TEXT NOT NULL CHECK (definition_sha256 REGEXP '^[0-9a-f]{64}$'),
    created_at          UTC_TEXT NOT NULL DEFAULT (utc_now()),
    PRIMARY KEY (id, version),
    UNIQUE (fingerprint)
);

CREATE TRIGGER immutable_canonical_schemas_UPDATE BEFORE UPDATE ON canonical_schemas
BEGIN
    SELECT RAISE(ABORT, 'canonical schema definitions are immutable');
END;

CREATE TRIGGER immutable_canonical_schemas_DELETE BEFORE DELETE ON canonical_schemas
BEGIN
    SELECT RAISE(ABORT, 'canonical schema definitions are immutable');
END;

-- Registered user-provided recordings normalized into custom canonical
-- schemas. Exchange acquisition and local trade/depth imports keep their
-- existing tables and constraints; custom observations register here.
CREATE TABLE canonical_recordings (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    exchange            TEXT NOT NULL CHECK (trim(exchange) <> ''),
    instrument_id       INT NOT NULL CHECK (typeof(instrument_id) = 'integer') REFERENCES catalog_instruments(id),
    storage_root_key    TEXT NOT NULL CHECK (trim(storage_root_key) <> ''),
    relative_path       TEXT NOT NULL CHECK (
        relative_path <> ''
        AND substr(relative_path, 1, 1) <> '/'
        AND instr(relative_path, char(92)) = 0
        AND relative_path NOT REGEXP '(^|/)[.]{1,2}(/|$)'
    ),
    sha256              TEXT NOT NULL CHECK (sha256 REGEXP '^[0-9a-f]{64}$'),
    size_bytes          INT NOT NULL CHECK (typeof(size_bytes) = 'integer' AND size_bytes > 0),
    format              TEXT NOT NULL CHECK (format IN ('csv', 'jsonl')),
    container           TEXT NOT NULL DEFAULT 'plain' CHECK (container IN ('plain', 'gzip', 'zip', 'tar_gzip')),
    member              TEXT CHECK (member IS NULL OR trim(member) <> ''),
    header              BOOLEAN CHECK (header IS NULL OR header IN (0, 1)),
    delimiter           TEXT CHECK (delimiter IS NULL OR length(delimiter) = 1),
    description         TEXT CHECK (description IS NULL OR length(description) <= 1024),
    created_at          UTC_TEXT NOT NULL DEFAULT (utc_now()),
    UNIQUE (storage_root_key, relative_path, sha256)
);

CREATE INDEX canonical_recordings_instrument_idx
    ON canonical_recordings(instrument_id);

CREATE TRIGGER immutable_canonical_recordings_UPDATE BEFORE UPDATE ON canonical_recordings
BEGIN
    SELECT RAISE(ABORT, 'canonical recordings are immutable');
END;

CREATE TRIGGER immutable_canonical_recordings_DELETE BEFORE DELETE ON canonical_recordings
BEGIN
    SELECT RAISE(ABORT, 'canonical recordings are immutable');
END;

CREATE TABLE canonical_datasets (
    id                            INTEGER PRIMARY KEY AUTOINCREMENT,
    canonical_schema_id           TEXT NOT NULL,
    canonical_schema_version      INT NOT NULL CHECK (typeof(canonical_schema_version) = 'integer'),
    canonical_schema_fingerprint  TEXT NOT NULL CHECK (canonical_schema_fingerprint REGEXP '^[0-9a-f]{64}$'),
    profile_id                    TEXT NOT NULL CHECK (trim(profile_id) <> ''),
    profile_fingerprint           TEXT NOT NULL CHECK (profile_fingerprint REGEXP '^[0-9a-f]{64}$'),
    data_type                     TEXT NOT NULL DEFAULT 'custom' CHECK (data_type = 'custom'),
    instrument_id                 INT NOT NULL CHECK (typeof(instrument_id) = 'integer') REFERENCES catalog_instruments(id),
    exchange_id                   INT CHECK (exchange_id IS NULL OR typeof(exchange_id) = 'integer') REFERENCES catalog_exchanges(id),
    stream_id                     TEXT NOT NULL CHECK (trim(stream_id) <> ''),
    instrument_namespace          TEXT,
    start_timestamp_ns            INT NOT NULL CHECK (typeof(start_timestamp_ns) = 'integer'),
    end_timestamp_ns              INT NOT NULL CHECK (typeof(end_timestamp_ns) = 'integer'),
    rows                          INT NOT NULL CHECK (typeof(rows) = 'integer' AND rows > 0),
    files_written                 INT NOT NULL CHECK (typeof(files_written) = 'integer' AND files_written > 0),
    storage_root                  TEXT NOT NULL CHECK (trim(storage_root) <> ''),
    manifest_path                 TEXT NOT NULL CHECK (trim(manifest_path) <> ''),
    manifest_sha256               TEXT NOT NULL CHECK (manifest_sha256 REGEXP '^[0-9a-f]{64}$'),
    integrity_status              TEXT NOT NULL CHECK (integrity_status IN ('ok', 'degraded')),
    engine_job_id                 INT NOT NULL CHECK (typeof(engine_job_id) = 'integer'),
    engine_dataset_id             TEXT NOT NULL CHECK (engine_dataset_id REGEXP '^[0-9]+$'),
    status                        TEXT NOT NULL DEFAULT 'complete' CHECK (status IN ('complete', 'superseded')),
    evidence                      JSON_TEXT NOT NULL CHECK (json_valid(evidence) AND json_type(evidence) = 'object'),
    created_at                    UTC_TEXT NOT NULL DEFAULT (utc_now()),
    CHECK (end_timestamp_ns >= start_timestamp_ns),
    FOREIGN KEY (canonical_schema_id, canonical_schema_version)
        REFERENCES canonical_schemas(id, version),
    UNIQUE (storage_root, manifest_sha256),
    UNIQUE (instrument_id, engine_dataset_id)
);

CREATE INDEX canonical_datasets_schema_idx
    ON canonical_datasets(canonical_schema_id, canonical_schema_version);

CREATE INDEX canonical_datasets_instrument_idx
    ON canonical_datasets(instrument_id);

CREATE INDEX canonical_datasets_time_idx
    ON canonical_datasets(start_timestamp_ns, end_timestamp_ns);

CREATE TABLE canonical_dataset_files (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_id          INT NOT NULL REFERENCES canonical_datasets(id) ON DELETE CASCADE,
    relative_path       TEXT NOT NULL CHECK (
        relative_path <> ''
        AND substr(relative_path, 1, 1) <> '/'
        AND instr(relative_path, char(92)) = 0
        AND relative_path NOT REGEXP '(^|/)[.]{1,2}(/|$)'
    ),
    sha256              TEXT NOT NULL CHECK (sha256 REGEXP '^[0-9a-f]{64}$'),
    size_bytes          INT NOT NULL CHECK (typeof(size_bytes) = 'integer' AND size_bytes > 0),
    rows                INT NOT NULL CHECK (typeof(rows) = 'integer' AND rows >= 0),
    row_groups          INT NOT NULL CHECK (typeof(row_groups) = 'integer' AND row_groups >= 0),
    start_timestamp_ns  INT CHECK (start_timestamp_ns IS NULL OR typeof(start_timestamp_ns) = 'integer'),
    end_timestamp_ns    INT CHECK (end_timestamp_ns IS NULL OR typeof(end_timestamp_ns) = 'integer'),
    UNIQUE (dataset_id, relative_path)
);

CREATE INDEX canonical_dataset_files_dataset_idx
    ON canonical_dataset_files(dataset_id);

CREATE TABLE canonical_dataset_inputs (
    dataset_id          INT NOT NULL REFERENCES canonical_datasets(id) ON DELETE CASCADE,
    recording_id        INT NOT NULL REFERENCES canonical_recordings(id),
    input_sha256        TEXT NOT NULL CHECK (input_sha256 REGEXP '^[0-9a-f]{64}$'),
    PRIMARY KEY (dataset_id, recording_id)
);

CREATE INDEX canonical_dataset_inputs_recording_idx
    ON canonical_dataset_inputs(recording_id);

CREATE VIEW canonical_publications AS
SELECT
    d.id,
    d.canonical_schema_id,
    d.canonical_schema_version,
    d.canonical_schema_fingerprint,
    d.profile_id,
    d.profile_fingerprint,
    d.data_type,
    d.instrument_id,
    d.exchange_id,
    d.stream_id,
    d.instrument_namespace,
    d.start_timestamp_ns,
    d.end_timestamp_ns,
    d.rows,
    d.files_written,
    d.storage_root,
    d.manifest_path,
    d.manifest_sha256,
    d.integrity_status,
    d.status,
    d.created_at,
    s.description AS schema_description,
    s.definition AS schema_definition
FROM canonical_datasets d
JOIN canonical_schemas s
  ON s.id = d.canonical_schema_id AND s.version = d.canonical_schema_version;

CREATE VIEW canonical_publication_files AS
SELECT
    f.id,
    f.dataset_id,
    f.relative_path,
    f.sha256,
    f.size_bytes,
    f.rows,
    f.row_groups,
    f.start_timestamp_ns,
    f.end_timestamp_ns
FROM canonical_dataset_files f;
