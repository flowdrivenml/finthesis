-- Framework metadata only; core migrations remain separate.


CREATE TABLE IF NOT EXISTS forge_meta_database_identity (
    singleton BOOLEAN CHECK(singleton IN (0,1)) PRIMARY KEY NOT NULL DEFAULT TRUE CHECK (singleton),
    database_id UUID_TEXT CHECK(valid_uuid(database_id)) NOT NULL,
    purpose TEXT NOT NULL CHECK (purpose IN ('production', 'testing'))
);

CREATE TABLE IF NOT EXISTS forge_meta_schema_migrations (
    stream TEXT NOT NULL,
    version INT NOT NULL CHECK (version > 0),
    name TEXT NOT NULL,
    checksum TEXT NOT NULL CHECK (checksum REGEXP '^[0-9a-f]{64}$'),
    applied_at UTC_TEXT NOT NULL DEFAULT (utc_now()),
    PRIMARY KEY (stream, version),
    UNIQUE (stream, name)
);
