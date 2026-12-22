-- Recording identity and unified custom publication infrastructure.
--
-- 1. Rebuild canonical_recordings with the immutable interpretation identity:
--    the same bytes registered with a different financial instrument, format,
--    container, member, header or delimiter configuration is a different
--    recording. The previous table-level UNIQUE (storage_root_key,
--    relative_path, sha256) could not express that contract and blocked
--    registering two byte-identical archive members, so it is replaced by a
--    full identity constraint. Engine inspection evidence (produced by
--    finthesis-normalize --canonical-recording-inspect) is retained per row so
--    preparation never re-opens the recording.
-- 2. canonical_datasets gains merge support: instrument_id and stream_id
--    become nullable (a homogeneous merge spans several instruments), the
--    per-instrument uniqueness of engine_dataset_id is replaced by a plain
--    index (identity stays guaranteed by UNIQUE (storage_root,
--    manifest_sha256)), and an operation column distinguishes normalize from
--    merge publications.
-- 3. canonical_dataset_merge_inputs records merge lineage at the registry
--    level; canonical_id_sequences allocates internal job/dataset identities
--    so users never invent them; dataset_publications_unified exposes one
--    browsing view over built-in and custom publications.
--
-- Rebuild safety and checksum compatibility:
-- canonical_dataset_files and canonical_dataset_inputs reference
-- canonical_datasets with ON DELETE CASCADE. They are detached into temporary
-- saved tables without foreign keys before canonical_datasets is dropped, then
-- rebuilt and repopulated after the new parent table exists, so migrations
-- running with foreign keys enabled preserve every registration and
-- relationship.
--
-- An earlier experimental revision of this file performed DROP TABLE
-- canonical_datasets without detaching those child tables. Its checksum is
-- accepted for previously migrated experimental registries through
-- SUPERSEDED_MIGRATION_CHECKSUMS in forge/shared/database/migrations.py. Rows
-- already deleted by that earlier revision cannot be reconstructed by a
-- migration and must be re-registered from retained Engine evidence and
-- physical publications.

DROP VIEW IF EXISTS canonical_publications;
DROP VIEW IF EXISTS canonical_publication_files;

CREATE TABLE "canonical_recordings_rebuild" (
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
    evidence            JSON_TEXT CHECK (evidence IS NULL OR (json_valid(evidence) AND json_type(evidence) = 'object')),
    created_at          UTC_TEXT NOT NULL DEFAULT (utc_now())
);

INSERT INTO "canonical_recordings_rebuild"
    (id,exchange,instrument_id,storage_root_key,relative_path,sha256,size_bytes,
     format,container,member,header,delimiter,description,evidence,created_at)
SELECT
    id,exchange,instrument_id,storage_root_key,relative_path,sha256,size_bytes,
    format,container,member,header,delimiter,description,NULL,created_at
FROM canonical_recordings;

CREATE TABLE "canonical_dataset_inputs_saved" (
    dataset_id          INT NOT NULL,
    recording_id        INT NOT NULL,
    input_sha256        TEXT NOT NULL CHECK (input_sha256 REGEXP '^[0-9a-f]{64}$'),
    PRIMARY KEY (dataset_id, recording_id)
);

INSERT INTO "canonical_dataset_inputs_saved"
    (dataset_id,recording_id,input_sha256)
SELECT dataset_id,recording_id,input_sha256 FROM canonical_dataset_inputs;

CREATE TABLE "canonical_dataset_files_saved" (
    id                  INTEGER PRIMARY KEY,
    dataset_id          INT NOT NULL,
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

INSERT INTO "canonical_dataset_files_saved"
    (id,dataset_id,relative_path,sha256,size_bytes,rows,row_groups,
     start_timestamp_ns,end_timestamp_ns)
SELECT
    id,dataset_id,relative_path,sha256,size_bytes,rows,row_groups,
    start_timestamp_ns,end_timestamp_ns
FROM canonical_dataset_files;

DROP TABLE canonical_dataset_inputs;
DROP TABLE canonical_recordings;
DROP TABLE canonical_dataset_files;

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
    evidence            JSON_TEXT CHECK (evidence IS NULL OR (json_valid(evidence) AND json_type(evidence) = 'object')),
    created_at          UTC_TEXT NOT NULL DEFAULT (utc_now())
);

INSERT INTO canonical_recordings
    (id,exchange,instrument_id,storage_root_key,relative_path,sha256,size_bytes,
     format,container,member,header,delimiter,description,evidence,created_at)
SELECT
    id,exchange,instrument_id,storage_root_key,relative_path,sha256,size_bytes,
    format,container,member,header,delimiter,description,evidence,created_at
FROM "canonical_recordings_rebuild";

DROP TABLE "canonical_recordings_rebuild";

-- Immutable interpretation identity: storage location, content fingerprint,
-- financial identity and every property that affects interpretation.
CREATE UNIQUE INDEX canonical_recordings_identity ON canonical_recordings(
    storage_root_key,
    relative_path,
    sha256,
    exchange,
    instrument_id,
    format,
    container,
    COALESCE(member, ''),
    COALESCE(header, -1),
    COALESCE(delimiter, '')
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

-- Merge-capable custom publications.
CREATE TABLE "canonical_datasets_rebuild" (
    id                            INTEGER PRIMARY KEY AUTOINCREMENT,
    canonical_schema_id           TEXT NOT NULL,
    canonical_schema_version      INT NOT NULL CHECK (typeof(canonical_schema_version) = 'integer'),
    canonical_schema_fingerprint  TEXT NOT NULL CHECK (canonical_schema_fingerprint REGEXP '^[0-9a-f]{64}$'),
    profile_id                    TEXT NOT NULL CHECK (trim(profile_id) <> ''),
    profile_fingerprint           TEXT NOT NULL CHECK (profile_fingerprint REGEXP '^[0-9a-f]{64}$'),
    data_type                     TEXT NOT NULL DEFAULT 'custom' CHECK (data_type = 'custom'),
    instrument_id                 INT CHECK (instrument_id IS NULL OR typeof(instrument_id) = 'integer') REFERENCES catalog_instruments(id),
    exchange_id                   INT CHECK (exchange_id IS NULL OR typeof(exchange_id) = 'integer') REFERENCES catalog_exchanges(id),
    stream_id                     TEXT CHECK (stream_id IS NULL OR trim(stream_id) <> ''),
    instrument_namespace          TEXT,
    start_timestamp_ns            INT NOT NULL CHECK (typeof(start_timestamp_ns) = 'integer'),
    end_timestamp_ns              INT NOT NULL CHECK (typeof(end_timestamp_ns) = 'integer'),
    rows                          INT NOT NULL CHECK (typeof(rows) = 'integer' AND rows > 0),
    files_written                 INT NOT NULL CHECK (typeof(files_written) = 'integer' AND files_written > 0),
    storage_root                  TEXT NOT NULL CHECK (trim(storage_root) <> ''),
    manifest_path                 TEXT NOT NULL CHECK (trim(manifest_path) <> ''),
    manifest_sha256               TEXT NOT NULL CHECK (manifest_sha256 REGEXP '^[0-9a-f]{64}$'),
    integrity_status              TEXT NOT NULL CHECK (integrity_status IN ('ok', 'degraded')),
    operation                     TEXT NOT NULL DEFAULT 'normalize' CHECK (operation IN ('normalize', 'merge')),
    engine_job_id                 INT NOT NULL CHECK (typeof(engine_job_id) = 'integer'),
    engine_dataset_id             TEXT NOT NULL CHECK (engine_dataset_id REGEXP '^[0-9]+$'),
    status                        TEXT NOT NULL DEFAULT 'complete' CHECK (status IN ('complete', 'superseded')),
    evidence                      JSON_TEXT NOT NULL CHECK (json_valid(evidence) AND json_type(evidence) = 'object'),
    created_at                    UTC_TEXT NOT NULL DEFAULT (utc_now()),
    CHECK (end_timestamp_ns >= start_timestamp_ns),
    FOREIGN KEY (canonical_schema_id, canonical_schema_version)
        REFERENCES canonical_schemas(id, version),
    UNIQUE (storage_root, manifest_sha256)
);

INSERT INTO "canonical_datasets_rebuild"
    (id,canonical_schema_id,canonical_schema_version,canonical_schema_fingerprint,
     profile_id,profile_fingerprint,data_type,instrument_id,exchange_id,stream_id,
     instrument_namespace,start_timestamp_ns,end_timestamp_ns,rows,files_written,
     storage_root,manifest_path,manifest_sha256,integrity_status,engine_job_id,
     engine_dataset_id,status,evidence,created_at)
SELECT
    id,canonical_schema_id,canonical_schema_version,canonical_schema_fingerprint,
    profile_id,profile_fingerprint,data_type,instrument_id,exchange_id,stream_id,
    instrument_namespace,start_timestamp_ns,end_timestamp_ns,rows,files_written,
    storage_root,manifest_path,manifest_sha256,integrity_status,engine_job_id,
    engine_dataset_id,status,evidence,created_at
FROM canonical_datasets;

DROP TABLE canonical_datasets;

CREATE TABLE canonical_datasets (
    id                            INTEGER PRIMARY KEY AUTOINCREMENT,
    canonical_schema_id           TEXT NOT NULL,
    canonical_schema_version      INT NOT NULL CHECK (typeof(canonical_schema_version) = 'integer'),
    canonical_schema_fingerprint  TEXT NOT NULL CHECK (canonical_schema_fingerprint REGEXP '^[0-9a-f]{64}$'),
    profile_id                    TEXT NOT NULL CHECK (trim(profile_id) <> ''),
    profile_fingerprint           TEXT NOT NULL CHECK (profile_fingerprint REGEXP '^[0-9a-f]{64}$'),
    data_type                     TEXT NOT NULL DEFAULT 'custom' CHECK (data_type = 'custom'),
    instrument_id                 INT CHECK (instrument_id IS NULL OR typeof(instrument_id) = 'integer') REFERENCES catalog_instruments(id),
    exchange_id                   INT CHECK (exchange_id IS NULL OR typeof(exchange_id) = 'integer') REFERENCES catalog_exchanges(id),
    stream_id                     TEXT CHECK (stream_id IS NULL OR trim(stream_id) <> ''),
    instrument_namespace          TEXT,
    start_timestamp_ns            INT NOT NULL CHECK (typeof(start_timestamp_ns) = 'integer'),
    end_timestamp_ns              INT NOT NULL CHECK (typeof(end_timestamp_ns) = 'integer'),
    rows                          INT NOT NULL CHECK (typeof(rows) = 'integer' AND rows > 0),
    files_written                 INT NOT NULL CHECK (typeof(files_written) = 'integer' AND files_written > 0),
    storage_root                  TEXT NOT NULL CHECK (trim(storage_root) <> ''),
    manifest_path                 TEXT NOT NULL CHECK (trim(manifest_path) <> ''),
    manifest_sha256               TEXT NOT NULL CHECK (manifest_sha256 REGEXP '^[0-9a-f]{64}$'),
    integrity_status              TEXT NOT NULL CHECK (integrity_status IN ('ok', 'degraded')),
    operation                     TEXT NOT NULL DEFAULT 'normalize' CHECK (operation IN ('normalize', 'merge')),
    engine_job_id                 INT NOT NULL CHECK (typeof(engine_job_id) = 'integer'),
    engine_dataset_id             TEXT NOT NULL CHECK (engine_dataset_id REGEXP '^[0-9]+$'),
    status                        TEXT NOT NULL DEFAULT 'complete' CHECK (status IN ('complete', 'superseded')),
    evidence                      JSON_TEXT NOT NULL CHECK (json_valid(evidence) AND json_type(evidence) = 'object'),
    created_at                    UTC_TEXT NOT NULL DEFAULT (utc_now()),
    CHECK (end_timestamp_ns >= start_timestamp_ns),
    FOREIGN KEY (canonical_schema_id, canonical_schema_version)
        REFERENCES canonical_schemas(id, version),
    UNIQUE (storage_root, manifest_sha256)
);

INSERT INTO canonical_datasets
    (id,canonical_schema_id,canonical_schema_version,canonical_schema_fingerprint,
     profile_id,profile_fingerprint,data_type,instrument_id,exchange_id,stream_id,
     instrument_namespace,start_timestamp_ns,end_timestamp_ns,rows,files_written,
     storage_root,manifest_path,manifest_sha256,integrity_status,operation,
     engine_job_id,engine_dataset_id,status,evidence,created_at)
SELECT
    id,canonical_schema_id,canonical_schema_version,canonical_schema_fingerprint,
    profile_id,profile_fingerprint,data_type,instrument_id,exchange_id,stream_id,
    instrument_namespace,start_timestamp_ns,end_timestamp_ns,rows,files_written,
    storage_root,manifest_path,manifest_sha256,integrity_status,'normalize',
    engine_job_id,engine_dataset_id,status,evidence,created_at
FROM "canonical_datasets_rebuild";

DROP TABLE "canonical_datasets_rebuild";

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

INSERT INTO canonical_dataset_files
    (id,dataset_id,relative_path,sha256,size_bytes,rows,row_groups,
     start_timestamp_ns,end_timestamp_ns)
SELECT
    id,dataset_id,relative_path,sha256,size_bytes,rows,row_groups,
    start_timestamp_ns,end_timestamp_ns
FROM "canonical_dataset_files_saved";

DROP TABLE "canonical_dataset_files_saved";

CREATE INDEX canonical_dataset_files_dataset_idx
    ON canonical_dataset_files(dataset_id);

CREATE TABLE canonical_dataset_inputs (
    dataset_id          INT NOT NULL REFERENCES canonical_datasets(id) ON DELETE CASCADE,
    recording_id        INT NOT NULL REFERENCES canonical_recordings(id),
    input_sha256        TEXT NOT NULL CHECK (input_sha256 REGEXP '^[0-9a-f]{64}$'),
    PRIMARY KEY (dataset_id, recording_id)
);

INSERT INTO canonical_dataset_inputs
    (dataset_id,recording_id,input_sha256)
SELECT dataset_id,recording_id,input_sha256 FROM "canonical_dataset_inputs_saved";

DROP TABLE "canonical_dataset_inputs_saved";

CREATE TABLE canonical_dataset_merge_inputs (
    dataset_id              INT NOT NULL REFERENCES canonical_datasets(id) ON DELETE CASCADE,
    input_dataset_id        INT NOT NULL REFERENCES canonical_datasets(id),
    input_manifest_sha256   TEXT NOT NULL CHECK (input_manifest_sha256 REGEXP '^[0-9a-f]{64}$'),
    input_rows              INT NOT NULL CHECK (typeof(input_rows) = 'integer' AND input_rows >= 0),
    PRIMARY KEY (dataset_id, input_dataset_id),
    CHECK (dataset_id <> input_dataset_id)
);

CREATE INDEX canonical_datasets_schema_idx
    ON canonical_datasets(canonical_schema_id, canonical_schema_version);

CREATE INDEX canonical_datasets_instrument_idx
    ON canonical_datasets(instrument_id);

CREATE INDEX canonical_datasets_time_idx
    ON canonical_datasets(start_timestamp_ns, end_timestamp_ns);

CREATE INDEX canonical_datasets_engine_idx
    ON canonical_datasets(engine_dataset_id);

CREATE INDEX canonical_dataset_inputs_recording_idx
    ON canonical_dataset_inputs(recording_id);

-- Internal identity allocation so users never invent job or dataset IDs.
CREATE TABLE canonical_id_sequences (
    name        TEXT PRIMARY KEY NOT NULL CHECK (name IN ('job', 'dataset')),
    next_value  INT NOT NULL CHECK (typeof(next_value) = 'integer' AND next_value >= 1)
);

INSERT INTO canonical_id_sequences(name, next_value) VALUES ('job', 1), ('dataset', 1);

CREATE TRIGGER immutable_canonical_id_sequences_UPDATE BEFORE UPDATE ON canonical_id_sequences
BEGIN
    SELECT CASE WHEN NEW.next_value <= OLD.next_value THEN
        RAISE(ABORT, 'canonical identity sequences only advance')
    END;
END;

CREATE TRIGGER immutable_canonical_id_sequences_DELETE BEFORE DELETE ON canonical_id_sequences
BEGIN
    SELECT RAISE(ABORT, 'canonical identity sequences are immutable');
END;

DROP VIEW IF EXISTS canonical_publications;
DROP VIEW IF EXISTS canonical_publication_files;

-- One browsing view over built-in and custom canonical publications.
CREATE VIEW dataset_publications_unified AS
SELECT
    'custom' AS registry,
    d.id AS dataset_id,
    d.canonical_schema_id AS schema_id,
    d.canonical_schema_version AS schema_version,
    d.canonical_schema_fingerprint AS schema_fingerprint,
    d.operation,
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
    NULL AS publication_id
FROM canonical_datasets d
UNION ALL
SELECT
    'builtin' AS registry,
    NULL AS dataset_id,
    NULL AS schema_id,
    NULL AS schema_version,
    NULL AS schema_fingerprint,
    p.operation,
    CASE p.operation WHEN 'normalize' THEN 'trade_l2' ELSE 'trade_l2' END AS data_type,
    NULL AS instrument_id,
    NULL AS exchange_id,
    NULL AS stream_id,
    p.instrument_namespace,
    NULL AS start_timestamp_ns,
    NULL AS end_timestamp_ns,
    NULL AS rows,
    NULL AS files_written,
    p.storage_root,
    p.manifest_path,
    NULL AS manifest_sha256,
    NULL AS integrity_status,
    'complete' AS status,
    NULL AS created_at,
    p.id AS publication_id
FROM historical_dataset_publications p;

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
    d.operation,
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
