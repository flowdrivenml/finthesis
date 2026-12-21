CREATE TABLE catalog_exchanges (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    code        TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    created_at  UTC_TEXT NOT NULL DEFAULT (utc_now())
);

CREATE TABLE catalog_instruments (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    exchange_id         INT CHECK(exchange_id IS NULL OR typeof(exchange_id)='integer') NOT NULL
                            REFERENCES catalog_exchanges(id),
    symbol              TEXT NOT NULL,
    instrument_type     TEXT NOT NULL,
    market_category     TEXT NOT NULL,
    base_asset          TEXT,
    quote_asset         TEXT,
    settlement_asset    TEXT,
    launch_time_ns      INT CHECK(launch_time_ns IS NULL OR typeof(launch_time_ns)='integer'),
    expiry_ns           INT CHECK(expiry_ns IS NULL OR typeof(expiry_ns)='integer'),
    strike DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(strike)),
    option_type         TEXT,
    status              TEXT,
    created_at          UTC_TEXT NOT NULL DEFAULT (utc_now()),
    updated_at          UTC_TEXT NOT NULL DEFAULT (utc_now()),
    UNIQUE (
        exchange_id,
        instrument_type,
        market_category,
        symbol
    )
);

CREATE TABLE catalog_instrument_specs (
    instrument_id          INT CHECK(instrument_id IS NULL OR typeof(instrument_id)='integer') PRIMARY KEY NOT NULL
                               REFERENCES catalog_instruments(id)
                               ON DELETE CASCADE,
    quantity_type          TEXT NOT NULL,
    contract_value DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(contract_value)),
    contract_value_asset   TEXT,
    tick_size DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(tick_size)),
    qty_step DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(qty_step)),
    min_qty DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(min_qty)),
    max_qty DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(max_qty)),
    min_notional DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(min_notional)),
    fetched_at             UTC_TEXT NOT NULL
);

CREATE TABLE catalog_instrument_api_raw (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    instrument_id   INT CHECK(instrument_id IS NULL OR typeof(instrument_id)='integer') NOT NULL
                        REFERENCES catalog_instruments(id)
                        ON DELETE CASCADE,
    fetched_at      UTC_TEXT NOT NULL,
    raw_json JSON_TEXT CHECK(raw_json IS NULL OR json_valid(raw_json)) NOT NULL
);

CREATE INDEX idx_instruments_exchange
    ON catalog_instruments(exchange_id);

CREATE INDEX idx_instruments_symbol
    ON catalog_instruments(symbol);

CREATE INDEX idx_instrument_api_raw_instrument
    ON catalog_instrument_api_raw(instrument_id);

CREATE INDEX idx_instrument_api_raw_fetched
    ON catalog_instrument_api_raw(
        instrument_id,
        fetched_at DESC
    );

CREATE TABLE historical_datasets (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    exchange_id             INT CHECK(exchange_id IS NULL OR typeof(exchange_id)='integer')
                                REFERENCES catalog_exchanges(id),
    instrument_id           INT CHECK(instrument_id IS NULL OR typeof(instrument_id)='integer')
                                REFERENCES catalog_instruments(id),
    data_type               TEXT NOT NULL,
    start_timestamp_ns      INT CHECK(start_timestamp_ns IS NULL OR typeof(start_timestamp_ns)='integer') NOT NULL,
    end_timestamp_ns        INT CHECK(end_timestamp_ns IS NULL OR typeof(end_timestamp_ns)='integer') NOT NULL,
    storage_format          TEXT NOT NULL,
    storage_path            TEXT,
    status                  TEXT NOT NULL,
    failure_message         TEXT,
    created_at              UTC_TEXT NOT NULL DEFAULT (utc_now()),
    updated_at              UTC_TEXT NOT NULL DEFAULT (utc_now()),
    completed_at            UTC_TEXT,
    operation TEXT NOT NULL
        CHECK (operation IN ('normalize', 'merge', 'convert')),
    storage_root_key TEXT,
    manifest_path TEXT,
    result_report_path TEXT,
    operation_details JSON_TEXT CHECK(operation_details IS NULL OR json_valid(operation_details)) NOT NULL DEFAULT '{}',
    publication_id INT CHECK(publication_id IS NULL OR typeof(publication_id)='integer') REFERENCES historical_dataset_publications(id),
    primary_file TEXT,
    file_sha256 TEXT CHECK (file_sha256 REGEXP '^[0-9a-f]{64}$'),
    CHECK (
        completed_at IS NULL
        OR status IN ('complete','superseded')
    ),
    CHECK (
        data_type IN (
            'trade',
            'l2',
            'trade_l2'
        )
    ),
    CHECK (
        status IN (
            'pending',
            'processing',
            'complete',
            'failed','superseded'
        )
    ),
    CHECK (
        end_timestamp_ns >= start_timestamp_ns
    ),
    CONSTRAINT datasets_complete_publication_check CHECK (
        status <> 'complete'
        OR (
            storage_root_key IS NOT NULL
            AND trim(storage_root_key) <> ''
            AND storage_path IS NOT NULL
            AND trim(storage_path) <> ''
            AND completed_at IS NOT NULL
        )
    ),
    CONSTRAINT datasets_operation_details_object_check
        CHECK (json_type(operation_details) = 'object'),
    CONSTRAINT datasets_file_identity CHECK (
        num_nonnulls(publication_id, primary_file, file_sha256) IN (0, 3)
    )
);

CREATE TABLE historical_dataset_inputs (
    dataset_id              INT CHECK(dataset_id IS NULL OR typeof(dataset_id)='integer') NOT NULL
                                REFERENCES historical_datasets(id)
                                ON DELETE CASCADE,
    input_dataset_id        INT CHECK(input_dataset_id IS NULL OR typeof(input_dataset_id)='integer') NOT NULL
                                REFERENCES historical_datasets(id),
    PRIMARY KEY (
        dataset_id,
        input_dataset_id
    ),
    CHECK (
        dataset_id <> input_dataset_id
    )
);

CREATE TABLE catalog_instrument_metrics (
    instrument_id               INT CHECK(instrument_id IS NULL OR typeof(instrument_id)='integer') PRIMARY KEY NOT NULL
                                    REFERENCES catalog_instruments(id)
                                    ON DELETE CASCADE,
    last_price DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(last_price)),
    high_24h DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(high_24h)),
    low_24h DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(low_24h)),
    price_change_pct_24h DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(price_change_pct_24h)),
    volume_24h_native DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(volume_24h_native)),
    volume_24h_base DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(volume_24h_base)),
    volume_24h_quote DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(volume_24h_quote)),
    volume_24h_contracts DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(volume_24h_contracts)),
    turnover_24h DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(turnover_24h)),
    turnover_denomination       TEXT,
    open_interest DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(open_interest)),
    open_interest_value DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(open_interest_value)),
    funding_rate DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(funding_rate)),
    measured_at                 UTC_TEXT NOT NULL,
    updated_at                  UTC_TEXT NOT NULL DEFAULT (utc_now()),
    observation_id INT CHECK(observation_id IS NULL OR typeof(observation_id)='integer') REFERENCES catalog_metric_observations(id),
    turnover_estimated BOOLEAN CHECK(turnover_estimated IN (0,1)) NOT NULL DEFAULT FALSE,
    CHECK (
        last_price IS NULL
        OR last_price >= 0
    ),
    CHECK (
        high_24h IS NULL
        OR high_24h >= 0
    ),
    CHECK (
        low_24h IS NULL
        OR low_24h >= 0
    ),
    CHECK (
        volume_24h_native IS NULL
        OR volume_24h_native >= 0
    ),
    CHECK (
        volume_24h_base IS NULL
        OR volume_24h_base >= 0
    ),
    CHECK (
        volume_24h_quote IS NULL
        OR volume_24h_quote >= 0
    ),
    CHECK (
        volume_24h_contracts IS NULL
        OR volume_24h_contracts >= 0
    ),
    CHECK (
        turnover_24h IS NULL
        OR turnover_24h >= 0
    ),
    CHECK (
        open_interest IS NULL
        OR open_interest >= 0
    ),
    CHECK (
        open_interest_value IS NULL
        OR open_interest_value >= 0
    )
);

CREATE INDEX idx_instrument_metrics_turnover
    ON catalog_instrument_metrics(
        turnover_24h DESC
    );

CREATE INDEX idx_instrument_metrics_measured
    ON catalog_instrument_metrics(
        measured_at DESC
    );

CREATE INDEX idx_instrument_metrics_open_interest_value
    ON catalog_instrument_metrics(
        open_interest_value DESC
    );

CREATE INDEX idx_datasets_status
    ON historical_datasets(status);

CREATE INDEX idx_datasets_exchange
    ON historical_datasets(exchange_id);

CREATE INDEX idx_datasets_instrument
    ON historical_datasets(instrument_id);

CREATE INDEX idx_datasets_created
    ON historical_datasets(created_at DESC);

CREATE TABLE historical_raw_objects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    exchange_id INT CHECK(exchange_id IS NULL OR typeof(exchange_id)='integer') REFERENCES catalog_exchanges(id),
    scope_key TEXT NOT NULL CHECK (trim(scope_key) <> ''),
    scope_json JSON_TEXT CHECK(scope_json IS NULL OR json_valid(scope_json)) NOT NULL CHECK (json_type(scope_json) = 'object'),
    data_type TEXT NOT NULL CHECK (data_type IN ('trades', 'order_book_l2')),
    source_object_key TEXT NOT NULL CHECK (trim(source_object_key) <> ''),
    filename TEXT NOT NULL CHECK (trim(filename) <> ''),
    start_at UTC_TEXT,
    end_at UTC_TEXT,
    download_url TEXT,
    url_expires_at UTC_TEXT,
    source_etag TEXT,
    source_last_modified UTC_TEXT,
    remote_status TEXT NOT NULL DEFAULT 'available'
        CHECK (remote_status IN ('available', 'unavailable', 'unknown')),
    first_seen_at UTC_TEXT NOT NULL DEFAULT (utc_now()),
    last_seen_at UTC_TEXT NOT NULL DEFAULT (utc_now()),
    last_checked_at UTC_TEXT,
    source_metadata JSON_TEXT CHECK(source_metadata IS NULL OR json_valid(source_metadata)) NOT NULL DEFAULT '{}'
        CHECK (json_type(source_metadata) = 'object'),
    acquisition_method TEXT NOT NULL DEFAULT 'exchange_download' CHECK(acquisition_method IN ('exchange_download','local_copy')),
    raw_source_id INT CHECK(raw_source_id IS NULL OR typeof(raw_source_id)='integer') REFERENCES historical_raw_sources(id),
    venue_code TEXT CHECK(trim(venue_code)<>''),
    CONSTRAINT remote_archives_identity_key
        UNIQUE (exchange_id, scope_key, data_type, source_object_key),
    CHECK (end_at > start_at),
    CHECK((start_at IS NULL)=(end_at IS NULL))
);

CREATE INDEX remote_archives_selection_idx
    ON historical_raw_objects(exchange_id, scope_key, data_type, start_at);

CREATE TABLE historical_discovery_scans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    exchange_id INT CHECK(exchange_id IS NULL OR typeof(exchange_id)='integer') NOT NULL REFERENCES catalog_exchanges(id),
    scope_key TEXT NOT NULL CHECK (trim(scope_key) <> ''),
    scope_json JSON_TEXT CHECK(scope_json IS NULL OR json_valid(scope_json)) NOT NULL CHECK (json_type(scope_json) = 'object'),
    data_type TEXT NOT NULL CHECK (data_type IN ('trades', 'order_book_l2')),
    searched_start_at UTC_TEXT NOT NULL,
    searched_end_at UTC_TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'running'
        CHECK (status IN ('running', 'complete', 'partial', 'failed', 'cancelled')),
    started_at UTC_TEXT NOT NULL DEFAULT (utc_now()),
    completed_at UTC_TEXT,
    refresh_after UTC_TEXT,
    archives_found INT CHECK(archives_found IS NULL OR typeof(archives_found)='integer') NOT NULL DEFAULT 0 CHECK (archives_found >= 0),
    adapter_version TEXT,
    error_message TEXT,
    scan_metadata JSON_TEXT CHECK(scan_metadata IS NULL OR json_valid(scan_metadata)) NOT NULL DEFAULT '{}'
        CHECK (json_type(scan_metadata) = 'object'),
    CHECK (searched_end_at > searched_start_at),
    CHECK (
        status <> 'complete'
        OR (completed_at IS NOT NULL AND refresh_after IS NOT NULL)
    )
);

CREATE INDEX discovery_scans_coverage_idx
    ON historical_discovery_scans(
        exchange_id, scope_key, data_type,
        searched_start_at, searched_end_at, refresh_after
    ) WHERE status = 'complete';

CREATE TABLE historical_local_archives (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    remote_archive_id INT CHECK(remote_archive_id IS NULL OR typeof(remote_archive_id)='integer')
        REFERENCES historical_raw_objects(id),
    storage_root_key TEXT NOT NULL CHECK (trim(storage_root_key) <> ''),
    relative_path TEXT NOT NULL CHECK (
        relative_path <> ''
        AND substr(relative_path,1,1) <> '/'
        AND substr(relative_path,-1) <> '/'
        AND instr(relative_path,char(92)) = 0
        AND relative_path NOT REGEXP '(^|/)[.]{1,2}(/|$)'
    ),
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN (
            'pending', 'downloading', 'complete',
            'missing', 'corrupt', 'failed', 'deleted'
        )),
    bytes_written INT CHECK(bytes_written IS NULL OR typeof(bytes_written)='integer') CHECK (bytes_written >= 0),
    sha256 TEXT CHECK (sha256 REGEXP '^[0-9a-f]{64}$'),
    source_etag TEXT,
    source_last_modified UTC_TEXT,
    downloaded_at UTC_TEXT,
    last_verified_at UTC_TEXT,
    created_at UTC_TEXT NOT NULL DEFAULT (utc_now()),
    updated_at UTC_TEXT NOT NULL DEFAULT (utc_now()),
    failure_message TEXT,
    external_archive_id INT CHECK(external_archive_id IS NULL OR typeof(external_archive_id)='integer') REFERENCES historical_raw_interpretations(id),
    raw_object_id INT CHECK(raw_object_id IS NULL OR typeof(raw_object_id)='integer') REFERENCES historical_raw_objects(id),
    UNIQUE (storage_root_key, relative_path),
    CHECK (
        status <> 'complete'
        OR (
            bytes_written IS NOT NULL
            AND sha256 IS NOT NULL
            AND downloaded_at IS NOT NULL
        )
    ),
    CONSTRAINT local_archive_exactly_one_origin CHECK(num_nonnulls(remote_archive_id,external_archive_id)=1)
);

CREATE INDEX local_archives_remote_idx
    ON historical_local_archives(remote_archive_id);

CREATE INDEX local_archives_status_idx
    ON historical_local_archives(status);

CREATE TABLE historical_dataset_raw_inputs (
    dataset_id INT CHECK(dataset_id IS NULL OR typeof(dataset_id)='integer') NOT NULL REFERENCES historical_datasets(id),
    local_archive_id INT CHECK(local_archive_id IS NULL OR typeof(local_archive_id)='integer') NOT NULL REFERENCES historical_local_archives(id),
    input_sha256 TEXT NOT NULL CHECK (input_sha256 REGEXP '^[0-9a-f]{64}$'),
    PRIMARY KEY (dataset_id, local_archive_id)
);

CREATE INDEX dataset_raw_inputs_archive_idx
    ON historical_dataset_raw_inputs(local_archive_id);

CREATE TABLE historical_discovery_scan_archives (
    scan_id INT CHECK(scan_id IS NULL OR typeof(scan_id)='integer') NOT NULL REFERENCES historical_discovery_scans(id) ON DELETE CASCADE,
    remote_archive_id INT CHECK(remote_archive_id IS NULL OR typeof(remote_archive_id)='integer') NOT NULL REFERENCES historical_raw_objects(id),
    PRIMARY KEY (scan_id, remote_archive_id)
);

CREATE INDEX discovery_scan_archives_remote_idx
    ON historical_discovery_scan_archives(remote_archive_id);

CREATE TABLE catalog_metric_refreshes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scope_json JSON_TEXT CHECK(scope_json IS NULL OR json_valid(scope_json)) NOT NULL CHECK (json_type(scope_json)='object'),
    started_at UTC_TEXT NOT NULL DEFAULT (utc_now()),
    completed_at UTC_TEXT,
    status TEXT NOT NULL CHECK (status IN ('running','complete','partial','failed','cancelled')),
    source_outcomes JSON_TEXT CHECK(source_outcomes IS NULL OR json_valid(source_outcomes)) NOT NULL DEFAULT '[]' CHECK(json_type(source_outcomes)='array'),
    CHECK(status='running' OR completed_at IS NOT NULL)
);

CREATE TABLE catalog_metric_observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    refresh_id INT CHECK(refresh_id IS NULL OR typeof(refresh_id)='integer') NOT NULL REFERENCES catalog_metric_refreshes(id),
    instrument_id INT CHECK(instrument_id IS NULL OR typeof(instrument_id)='integer') NOT NULL REFERENCES catalog_instruments(id),
    fetched_at UTC_TEXT NOT NULL,
    source_observed_at UTC_TEXT,
    window_start UTC_TEXT NOT NULL,
    window_end UTC_TEXT NOT NULL,
    window_basis TEXT NOT NULL CHECK(window_basis IN ('source','fetch_time')),
    base_unit TEXT NOT NULL CHECK(trim(base_unit)<>''),
    quote_unit TEXT NOT NULL CHECK(trim(quote_unit)<>''),
    last_price DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(last_price)),
    base_volume DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(base_volume)),
    quote_volume DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(quote_volume)),
    contract_volume DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(contract_volume)),
    turnover DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(turnover)),
    turnover_unit TEXT,
    turnover_estimated BOOLEAN CHECK(turnover_estimated IN (0,1)) NOT NULL DEFAULT FALSE,
    open_interest DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(open_interest)),
    open_interest_unit TEXT,
    funding_rate DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(funding_rate)),
    mapping_version TEXT NOT NULL,
    raw_json JSON_TEXT CHECK(raw_json IS NULL OR json_valid(raw_json)) NOT NULL CHECK(json_type(raw_json)='object'),
    UNIQUE(refresh_id,instrument_id),
    CHECK(window_end>window_start),
    CHECK((turnover IS NULL)=(turnover_unit IS NULL)),
    CHECK((open_interest IS NULL)=(open_interest_unit IS NULL)),
    CHECK(turnover_unit IS NULL OR trim(turnover_unit)<>''),
    CHECK(last_price IS NULL OR (last_price>=0)),
    CHECK(base_volume IS NULL OR (base_volume>=0)),
    CHECK(quote_volume IS NULL OR (quote_volume>=0)),
    CHECK(contract_volume IS NULL OR (contract_volume>=0)),
    CHECK(turnover IS NULL OR (turnover>=0)),
    CHECK(open_interest IS NULL OR (open_interest>=0)),
    CHECK(funding_rate IS NULL OR (finite_decimal(funding_rate)))
);

CREATE INDEX metric_observations_latest_idx ON catalog_metric_observations(instrument_id,window_end DESC,fetched_at DESC,id DESC);

CREATE INDEX metric_refreshes_complete_idx ON catalog_metric_refreshes(completed_at DESC) WHERE status='complete';

CREATE TABLE ranking_snapshots (
    id UUID_TEXT CHECK(valid_uuid(id)) PRIMARY KEY NOT NULL,
    policy_name TEXT NOT NULL,
    policy_json JSON_TEXT CHECK(policy_json IS NULL OR json_valid(policy_json)) NOT NULL CHECK(json_type(policy_json)='object'),
    policy_sha256 TEXT NOT NULL CHECK(policy_sha256 REGEXP '^[a-f0-9]{64}$'),
    algorithm_version TEXT NOT NULL,
    comparison_currency TEXT,
    comparison_basis JSON_TEXT CHECK(comparison_basis IS NULL OR json_valid(comparison_basis)) NOT NULL,
    created_at UTC_TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('draft','published')),
    partial_universe BOOLEAN CHECK(partial_universe IN (0,1)) NOT NULL,
    universe_count INTEGER CHECK(universe_count IS NULL OR typeof(universe_count)='integer') NOT NULL CHECK(universe_count>0),
    included_count INTEGER CHECK(included_count IS NULL OR typeof(included_count)='integer') NOT NULL CHECK(included_count>0 AND included_count<=universe_count),
    published_at UTC_TEXT
);

CREATE INDEX ranking_snapshots_created_idx ON ranking_snapshots(created_at DESC,id);

CREATE TABLE ranking_entries (
    snapshot_id UUID_TEXT CHECK(valid_uuid(snapshot_id)) NOT NULL REFERENCES ranking_snapshots(id),
    instrument_id INT CHECK(instrument_id IS NULL OR typeof(instrument_id)='integer') NOT NULL REFERENCES catalog_instruments(id),
    instrument_reference TEXT NOT NULL,
    observation_id INT CHECK(observation_id IS NULL OR typeof(observation_id)='integer') REFERENCES catalog_metric_observations(id),
    position INTEGER CHECK(position IS NULL OR typeof(position)='integer') CHECK(position>0),
    score DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(score)) CHECK(score>=0),
    exclusion_reason TEXT,
    fallback_reason TEXT,
    conversion_id INT CHECK(conversion_id IS NULL OR typeof(conversion_id)='integer'),
    native_turnover DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(native_turnover)) CHECK(native_turnover>=0),
    native_unit TEXT,
    base_asset TEXT,
    group_rank INTEGER CHECK(group_rank IS NULL OR typeof(group_rank)='integer') CHECK(group_rank > 0),
    volume_unit TEXT,
    volume_estimated BOOLEAN CHECK(volume_estimated IN (0,1)),
    volume_evidence JSON_TEXT CHECK(volume_evidence IS NULL OR json_valid(volume_evidence)) CHECK(json_type(volume_evidence)='object'),
    instrument_metadata JSON_TEXT CHECK(instrument_metadata IS NULL OR json_valid(instrument_metadata))
    CHECK (json_type(instrument_metadata)='object'),
    PRIMARY KEY(snapshot_id,instrument_id),
    UNIQUE(snapshot_id,position),
    UNIQUE(snapshot_id,instrument_reference),
    CHECK((position IS NULL)=(exclusion_reason IS NOT NULL)),
    CHECK(position IS NULL OR (score IS NOT NULL AND observation_id IS NOT NULL)),
    CONSTRAINT ranking_entry_conversion_snapshot_fk FOREIGN KEY(snapshot_id,conversion_id)
        REFERENCES ranking_conversions(snapshot_id,id),
    CONSTRAINT ranking_volume_group_rank UNIQUE(snapshot_id,base_asset,group_rank),
    CONSTRAINT ranking_volume_evidence CHECK(
        volume_evidence IS NULL OR
        (volume_estimated IS NOT NULL AND
         ((position IS NULL AND group_rank IS NULL) OR
          (position IS NOT NULL AND group_rank IS NOT NULL AND base_asset IS NOT NULL
           AND volume_unit=base_asset)))
    )
);

CREATE INDEX ranking_entries_order_idx ON ranking_entries(snapshot_id,position);

CREATE TABLE historical_raw_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_key TEXT NOT NULL UNIQUE CHECK(trim(source_key)<>''),
    source_kind TEXT NOT NULL CHECK(source_kind IN ('recording','purchased','other')),
    root_uri TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_at UTC_TEXT NOT NULL DEFAULT (utc_now()),
    provider TEXT,
    product TEXT,
    provenance JSON_TEXT CHECK(provenance IS NULL OR json_valid(provenance)) NOT NULL DEFAULT '{}'
);

CREATE TABLE historical_raw_interpretations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    external_source_id INT CHECK(external_source_id IS NULL OR typeof(external_source_id)='integer') NOT NULL REFERENCES historical_raw_sources(id),
    source_object_key TEXT NOT NULL CHECK(trim(source_object_key)<>''),
    sha256 TEXT NOT NULL CHECK(sha256 REGEXP '^[a-f0-9]{64}$'),
    bytes_expected INT CHECK(bytes_expected IS NULL OR typeof(bytes_expected)='integer') NOT NULL CHECK(bytes_expected>=0),
    instrument_id INT CHECK(instrument_id IS NULL OR typeof(instrument_id)='integer') REFERENCES catalog_instruments(id),
    identity_json JSON_TEXT CHECK(identity_json IS NULL OR json_valid(identity_json)) NOT NULL CHECK(json_type(identity_json)='object'),
    specifications_json JSON_TEXT CHECK(specifications_json IS NULL OR json_valid(specifications_json)),
    data_type TEXT NOT NULL CHECK(data_type IN ('trades','order_book_l2')),
    declared_start_at UTC_TEXT,
    declared_end_at UTC_TEXT,
    format_profile TEXT,
    normalization_readiness TEXT NOT NULL CHECK(normalization_readiness IN ('requires_profile','requires_historical_specs','pending_engine_validation')),
    import_provenance JSON_TEXT CHECK(import_provenance IS NULL OR json_valid(import_provenance)) NOT NULL CHECK(json_type(import_provenance)='object'),
    created_at UTC_TEXT NOT NULL DEFAULT (utc_now()),
    raw_object_id INT CHECK(raw_object_id IS NULL OR typeof(raw_object_id)='integer') NOT NULL REFERENCES historical_raw_objects(id),
    binding_fingerprint TEXT NOT NULL DEFAULT 'legacy',
    UNIQUE(external_source_id,source_object_key,sha256,binding_fingerprint),
    CHECK((declared_start_at IS NULL)=(declared_end_at IS NULL)),
    CHECK(declared_end_at IS NULL OR declared_end_at>declared_start_at)
);

CREATE INDEX local_archives_external_idx ON historical_local_archives(external_archive_id);

CREATE TABLE catalog_instrument_syncs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scope_json JSON_TEXT CHECK(scope_json IS NULL OR json_valid(scope_json)) NOT NULL CHECK(json_type(scope_json)='object'),
    started_at UTC_TEXT NOT NULL DEFAULT (utc_now()),
    completed_at UTC_TEXT,
    status TEXT NOT NULL CHECK(status IN ('running','complete','partial','failed','cancelled')),
    source_outcomes JSON_TEXT CHECK(source_outcomes IS NULL OR json_valid(source_outcomes)) NOT NULL DEFAULT '[]' CHECK(json_type(source_outcomes)='array'),
    CHECK(status='running' OR completed_at IS NOT NULL)
);

CREATE INDEX instrument_syncs_completed_idx ON catalog_instrument_syncs(completed_at DESC);

CREATE TABLE catalog_instrument_sync_members (
    sync_id INT CHECK(sync_id IS NULL OR typeof(sync_id)='integer') NOT NULL REFERENCES catalog_instrument_syncs(id) ON DELETE CASCADE,
    instrument_id INT CHECK(instrument_id IS NULL OR typeof(instrument_id)='integer') NOT NULL REFERENCES catalog_instruments(id) ON DELETE CASCADE,
    PRIMARY KEY (sync_id, instrument_id)
);

CREATE INDEX instrument_sync_members_instrument_idx
    ON catalog_instrument_sync_members(instrument_id, sync_id DESC);

CREATE TABLE ranking_conversions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    snapshot_id UUID_TEXT CHECK(valid_uuid(snapshot_id)) NOT NULL REFERENCES ranking_snapshots(id),
    evidence_sha256 TEXT NOT NULL CHECK(evidence_sha256 REGEXP '^[a-f0-9]{64}$'),
    method TEXT NOT NULL CHECK(method IN ('identity','manual','equivalence','direct','bridged')),
    source_currency TEXT NOT NULL,
    comparison_currency TEXT NOT NULL,
    target_exchange TEXT NOT NULL,
    rate DECIMAL_TEXT COLLATE exact_decimal CHECK(finite_decimal(rate)) NOT NULL CHECK(rate>0),
    numerator TEXT NOT NULL CHECK(numerator REGEXP '^[1-9][0-9]*$'),
    denominator TEXT NOT NULL CHECK(denominator REGEXP '^[1-9][0-9]*$'),
    evidence_json JSON_TEXT CHECK(evidence_json IS NULL OR json_valid(evidence_json)) NOT NULL CHECK(json_type(evidence_json)='object'),
    UNIQUE(snapshot_id,evidence_sha256),
    UNIQUE(snapshot_id,id)
);

CREATE TABLE ranking_conversion_inputs (
    conversion_id INT CHECK(conversion_id IS NULL OR typeof(conversion_id)='integer') NOT NULL REFERENCES ranking_conversions(id),
    observation_id INT CHECK(observation_id IS NULL OR typeof(observation_id)='integer') NOT NULL REFERENCES catalog_metric_observations(id),
    leg_index INT CHECK(leg_index IS NULL OR typeof(leg_index)='integer') NOT NULL CHECK(leg_index IN (0,1)),
    PRIMARY KEY(conversion_id,leg_index),
    UNIQUE(conversion_id,observation_id)
);

CREATE INDEX conversion_inputs_observation_idx ON ranking_conversion_inputs(observation_id);

CREATE VIEW historical_external_sources AS SELECT * FROM historical_raw_sources;

CREATE UNIQUE INDEX raw_object_source_key ON historical_raw_objects(raw_source_id,source_object_key) WHERE acquisition_method='local_copy';

CREATE VIEW historical_remote_archives AS SELECT id,exchange_id,scope_key,scope_json,data_type,source_object_key,filename,start_at,end_at,download_url,url_expires_at,source_etag,source_last_modified,remote_status,first_seen_at,last_seen_at,last_checked_at,source_metadata FROM historical_raw_objects WHERE acquisition_method='exchange_download';

CREATE VIEW historical_external_archives AS SELECT id,external_source_id,source_object_key,sha256,bytes_expected,instrument_id,identity_json,specifications_json,data_type,declared_start_at,declared_end_at,format_profile,normalization_readiness,import_provenance,created_at FROM historical_raw_interpretations;

CREATE VIEW historical_legacy_raw_identity_map AS
 SELECT 'remote' AS legacy_origin,id AS legacy_id,id AS raw_object_id FROM historical_raw_objects WHERE acquisition_method='exchange_download'
 UNION ALL SELECT 'external',id,raw_object_id FROM historical_raw_interpretations;

CREATE TABLE historical_instrument_authority (
    instrument_id INTEGER PRIMARY KEY AUTOINCREMENT,
    namespace TEXT NOT NULL,
    identity_key TEXT NOT NULL,
    definition JSON_TEXT CHECK(definition IS NULL OR json_valid(definition)) NOT NULL,
    UNIQUE(namespace,identity_key),
    UNIQUE(namespace,instrument_id)
);

CREATE TABLE historical_specification_evidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    namespace TEXT NOT NULL,
    instrument_id INT CHECK(instrument_id IS NULL OR typeof(instrument_id)='integer') NOT NULL,
    fingerprint TEXT NOT NULL,
    definition JSON_TEXT CHECK(definition IS NULL OR json_valid(definition)) NOT NULL,
    evidence_kind TEXT NOT NULL DEFAULT 'historical_declaration'
 CHECK(evidence_kind IN ('historically_verified','historical_declaration','catalogue_inferred','reference_contract_inferred')),
    policy_version TEXT,
    source_instrument_id INT CHECK(source_instrument_id IS NULL OR typeof(source_instrument_id)='integer') REFERENCES catalog_instruments(id),
    source_observation_id INT CHECK(source_observation_id IS NULL OR typeof(source_observation_id)='integer') REFERENCES catalog_instrument_api_raw(id),
    source_observed_at UTC_TEXT,
    created_at UTC_TEXT NOT NULL DEFAULT (utc_now()),
    UNIQUE(namespace,instrument_id,fingerprint),
    FOREIGN KEY(namespace,instrument_id) REFERENCES historical_instrument_authority(namespace,instrument_id)
);

CREATE TABLE historical_registrations (
    id TEXT PRIMARY KEY NOT NULL,
    environment TEXT NOT NULL CHECK(environment IN ('production','testing')),
    recipe_sha256 TEXT NOT NULL,
    evidence JSON_TEXT CHECK(evidence IS NULL OR json_valid(evidence)) NOT NULL,
    created_at UTC_TEXT NOT NULL DEFAULT (utc_now())
);

CREATE TABLE historical_raw_bindings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    local_archive_id INT CHECK(local_archive_id IS NULL OR typeof(local_archive_id)='integer') NOT NULL REFERENCES historical_local_archives(id),
    interpretation_id INT CHECK(interpretation_id IS NULL OR typeof(interpretation_id)='integer') NOT NULL REFERENCES historical_raw_interpretations(id),
    created_at UTC_TEXT NOT NULL DEFAULT (utc_now()),
    UNIQUE(local_archive_id,interpretation_id)
);

CREATE INDEX specification_evidence_resolution ON historical_specification_evidence(namespace,instrument_id,evidence_kind,id DESC);

CREATE TABLE historical_family_authority (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    namespace TEXT NOT NULL,
    exchange TEXT NOT NULL,
    instrument_type TEXT NOT NULL CHECK(instrument_type IN ('perpetual','future','option')),
    market_category TEXT NOT NULL,
    identifier TEXT NOT NULL,
    UNIQUE(namespace,exchange,instrument_type,market_category,identifier)
);

CREATE TABLE historical_family_membership_evidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    family_id INT CHECK(family_id IS NULL OR typeof(family_id)='integer') NOT NULL REFERENCES historical_family_authority(id),
    namespace TEXT NOT NULL,
    instrument_id INT CHECK(instrument_id IS NULL OR typeof(instrument_id)='integer') NOT NULL,
    method TEXT NOT NULL CHECK(method IN ('observed','catalogue_inferred','archive_derived')),
    fingerprint TEXT NOT NULL CHECK(fingerprint REGEXP '^[a-f0-9]{64}$'),
    definition JSON_TEXT CHECK(definition IS NULL OR json_valid(definition)) NOT NULL CHECK(json_type(definition)='object'),
    created_at UTC_TEXT NOT NULL DEFAULT (utc_now()),
    FOREIGN KEY(namespace,instrument_id) REFERENCES historical_instrument_authority(namespace,instrument_id),
    UNIQUE(family_id,instrument_id,fingerprint)
);

CREATE INDEX family_membership_lookup ON historical_family_membership_evidence(family_id,instrument_id,id DESC);

CREATE TABLE historical_archive_identity_evidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    local_archive_id INT CHECK(local_archive_id IS NULL OR typeof(local_archive_id)='integer') NOT NULL REFERENCES historical_local_archives(id),
    input_sha256 TEXT NOT NULL,
    profile_fingerprint TEXT NOT NULL,
    policy_version TEXT NOT NULL,
    definition JSON_TEXT CHECK(definition IS NULL OR json_valid(definition)) NOT NULL CHECK(json_type(definition)='object'),
    created_at UTC_TEXT NOT NULL DEFAULT (utc_now()),
    UNIQUE(local_archive_id,input_sha256,profile_fingerprint,policy_version)
);

CREATE TABLE historical_metadata_enrichment_runs (
    id TEXT PRIMARY KEY NOT NULL,
    environment TEXT NOT NULL CHECK(environment IN ('production','testing')),
    policy_version TEXT NOT NULL,
    report JSON_TEXT CHECK(report IS NULL OR json_valid(report)) NOT NULL,
    created_at UTC_TEXT NOT NULL DEFAULT (utc_now())
);

CREATE TABLE historical_dataset_publications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    instrument_namespace TEXT NOT NULL,
    engine_dataset_id TEXT NOT NULL,
    operation TEXT NOT NULL CHECK (operation IN ('normalize','merge')),
    storage_root TEXT NOT NULL,
    manifest_path TEXT NOT NULL,
    evidence JSON_TEXT CHECK(evidence IS NULL OR json_valid(evidence)) NOT NULL,
    UNIQUE (instrument_namespace, engine_dataset_id)
);

CREATE UNIQUE INDEX datasets_legacy_engine_identity ON historical_datasets
    ((operation_details->>'instrument_namespace'),(operation_details->>'engine_dataset_id'))
    WHERE publication_id IS NULL AND json_type(operation_details,'$.engine_dataset_id') IS NOT NULL;

CREATE UNIQUE INDEX datasets_publication_file ON historical_datasets (publication_id, primary_file)
    WHERE primary_file IS NOT NULL;

CREATE TABLE historical_dataset_registration_migrations (
    legacy_dataset_id INT CHECK(legacy_dataset_id IS NULL OR typeof(legacy_dataset_id)='integer') PRIMARY KEY NOT NULL REFERENCES historical_datasets(id),
    publication_id INT CHECK(publication_id IS NULL OR typeof(publication_id)='integer') NOT NULL REFERENCES historical_dataset_publications(id)
);

CREATE TABLE historical_execution_runs (
    run_id text PRIMARY KEY NOT NULL,
    operation text NOT NULL CHECK (operation IN ('acquisition','normalize','merge','convert','pipeline')),
    action text NOT NULL CHECK (length(action) BETWEEN 1 AND 64),
    recipe text CHECK (length(recipe) <= 1024),
    recipe_source text CHECK (length(recipe_source) <= 4096),
    database_purpose text NOT NULL CHECK (database_purpose IN ('production','testing')),
    database_id UUID_TEXT CHECK(valid_uuid(database_id)) NOT NULL,
    parent_run_id text REFERENCES historical_execution_runs(run_id),
    started_at UTC_TEXT NOT NULL,
    finished_at UTC_TEXT,
    status text NOT NULL CHECK (status IN ('pending','running','completed','prepared','partial','failed','blocked','interrupted','cancelled','stopped','unknown')),
    summary JSON_TEXT CHECK(summary IS NULL OR json_valid(summary)) NOT NULL DEFAULT '{}' CHECK (length(CAST(summary AS BLOB)) <= 16384),
    artifact_root text NOT NULL,
    report_path text,
    error_summary text CHECK (length(error_summary) <= 512),
    created_at UTC_TEXT NOT NULL DEFAULT (utc_now()),
    updated_at UTC_TEXT NOT NULL DEFAULT (utc_now()),
    CHECK (parent_run_id IS NULL OR parent_run_id <> run_id),
    CHECK (finished_at IS NULL OR finished_at >= started_at),
    CHECK (run_id REGEXP ('^(' || operation || '-)?[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$')
        OR run_id REGEXP ('^' || operation || '-(execute|prepare|retry|register|recovery)-[0-9a-f-]{1,64}$'))
);

CREATE INDEX execution_runs_started_idx ON historical_execution_runs (started_at DESC, run_id);

CREATE INDEX execution_runs_operation_idx ON historical_execution_runs (operation, action, started_at DESC);

CREATE INDEX execution_runs_status_idx ON historical_execution_runs (status, started_at DESC);

CREATE INDEX execution_runs_recipe_idx ON historical_execution_runs (recipe, started_at DESC) WHERE recipe IS NOT NULL;

CREATE INDEX execution_runs_parent_idx ON historical_execution_runs (parent_run_id) WHERE parent_run_id IS NOT NULL;

CREATE TABLE historical_execution_attempts (
    attempt_id UUID_TEXT CHECK(valid_uuid(attempt_id)) PRIMARY KEY NOT NULL,
    run_id text NOT NULL REFERENCES historical_execution_runs(run_id),
    number integer NOT NULL CHECK (number > 0),
    action text NOT NULL,
    started_at UTC_TEXT NOT NULL,
    finished_at UTC_TEXT,
    status text NOT NULL CHECK (status IN ('running','completed','prepared','partial','failed','blocked','interrupted','cancelled','stopped','unknown')),
    outcome_path text,
    report_path text,
    error_summary text CHECK (length(error_summary) <= 512),
    UNIQUE (run_id, number),
    CHECK (finished_at IS NULL OR finished_at >= started_at)
);

CREATE TABLE historical_execution_resources (
    attempt_id UUID_TEXT CHECK(valid_uuid(attempt_id)) NOT NULL REFERENCES historical_execution_attempts(attempt_id),
    stage text NOT NULL CHECK (stage IN ('','acquire','normalize','merge','convert')),
    kind text NOT NULL CHECK (kind IN ('discovery_scan','remote_archive','local_archive','engine_execution','engine_publication','primary_file_dataset','prepared_batch','prepared_job','conversion_output','conversion_output_ref','report','child_run','source_publication','registry_publication')),
    reference text NOT NULL CHECK (length(reference) BETWEEN 1 AND 4096),
    PRIMARY KEY (attempt_id, stage, kind, reference)
);

CREATE TABLE historical_resolved_work (
    registry_id UUID_TEXT CHECK(valid_uuid(registry_id)) NOT NULL,
    operation text NOT NULL CHECK (operation IN ('normalize', 'merge', 'convert')),
    work_key text NOT NULL CHECK (length(work_key) = 64),
    owner text NOT NULL,
    evidence JSON_TEXT CHECK(evidence IS NULL OR json_valid(evidence)) NOT NULL,
    result JSON_TEXT CHECK(result IS NULL OR json_valid(result)),
    created_at UTC_TEXT NOT NULL DEFAULT (utc_now()),
    PRIMARY KEY (registry_id, operation, work_key)
);

CREATE TABLE historical_publication_supersessions (
    publication_id INT CHECK(publication_id IS NULL OR typeof(publication_id)='integer') PRIMARY KEY NOT NULL REFERENCES historical_dataset_publications(id),
    canonical_id INT CHECK(canonical_id IS NULL OR typeof(canonical_id)='integer') REFERENCES historical_dataset_publications(id),
    state text NOT NULL CHECK (state IN ('retained', 'retiring', 'removed')),
    cleanup_id UUID_TEXT CHECK(valid_uuid(cleanup_id)) NOT NULL,
    evidence JSON_TEXT CHECK(evidence IS NULL OR json_valid(evidence)) NOT NULL,
    created_at UTC_TEXT NOT NULL DEFAULT (utc_now()),
    removed_at UTC_TEXT,
    CHECK (publication_id <> canonical_id),
    CHECK ((state = 'removed') = (removed_at IS NOT NULL))
);

CREATE INDEX publication_supersessions_canonical
    ON historical_publication_supersessions (canonical_id);

CREATE TABLE historical_publication_work_evidence (
    publication_id INT CHECK(publication_id IS NULL OR typeof(publication_id)='integer') PRIMARY KEY NOT NULL REFERENCES historical_dataset_publications(id),
    work_key text NOT NULL CHECK (length(work_key) = 64),
    evidence JSON_TEXT CHECK(evidence IS NULL OR json_valid(evidence)) NOT NULL,
    verified_at UTC_TEXT NOT NULL DEFAULT (utc_now())
);

CREATE TABLE historical_publication_invalidations (
    publication_id INT CHECK(publication_id IS NULL OR typeof(publication_id)='integer') PRIMARY KEY NOT NULL REFERENCES historical_dataset_publications(id),
    source_publication_id INT CHECK(source_publication_id IS NULL OR typeof(source_publication_id)='integer') NOT NULL REFERENCES historical_dataset_publications(id),
    cleanup_id UUID_TEXT CHECK(valid_uuid(cleanup_id)) NOT NULL,
    evidence JSON_TEXT CHECK(evidence IS NULL OR json_valid(evidence)) NOT NULL,
    invalidated_at UTC_TEXT NOT NULL DEFAULT (utc_now()),
    CHECK (publication_id <> source_publication_id)
);

CREATE TABLE historical_converted_output_deletions (
    registry_id UUID_TEXT CHECK(valid_uuid(registry_id)) NOT NULL,
    work_key text NOT NULL CHECK (length(work_key) = 64),
    cleanup_id UUID_TEXT CHECK(valid_uuid(cleanup_id)) NOT NULL,
    state text NOT NULL CHECK (state IN ('retiring','removed')),
    evidence JSON_TEXT CHECK(evidence IS NULL OR json_valid(evidence)) NOT NULL,
    created_at UTC_TEXT NOT NULL DEFAULT (utc_now()),
    removed_at UTC_TEXT,
    PRIMARY KEY (registry_id, work_key),
    CHECK ((state='removed') = (removed_at IS NOT NULL))
);

CREATE TABLE historical_execution_run_deletions (
    run_id text NOT NULL,
    database_id UUID_TEXT CHECK(valid_uuid(database_id)) NOT NULL,
    database_purpose text NOT NULL CHECK (database_purpose IN ('production','testing')),
    mode text NOT NULL CHECK (mode IN ('history_only','full')),
    state text NOT NULL CHECK (state IN ('hidden','retiring','removed')),
    plan_id UUID_TEXT CHECK(valid_uuid(plan_id)) NOT NULL,
    plan_digest text NOT NULL,
    operation text NOT NULL,
    original_status text NOT NULL,
    parent_run_id text,
    receipt_path text NOT NULL,
    artifact_roots JSON_TEXT CHECK(artifact_roots IS NULL OR json_valid(artifact_roots)) CHECK(json_type(artifact_roots)='array') NOT NULL,
    created_at UTC_TEXT NOT NULL DEFAULT (utc_now()),
    PRIMARY KEY (database_id,run_id),
    CHECK ((mode='history_only') = (state='hidden'))
);

CREATE INDEX execution_run_deletions_plan_idx
    ON historical_execution_run_deletions(database_id,plan_id);

CREATE INDEX ranking_historical_snapshots_idx
ON ranking_snapshots (policy_name, published_at DESC, id DESC)
WHERE status = 'published' AND published_at IS NOT NULL;

CREATE TABLE research_projects (
    project_id UUID_TEXT CHECK(valid_uuid(project_id)) PRIMARY KEY NOT NULL,
    registered_at UTC_TEXT NOT NULL DEFAULT (utc_now())
);

CREATE TABLE research_results (
    result_id UUID_TEXT CHECK(valid_uuid(result_id)) PRIMARY KEY NOT NULL,
    project_id UUID_TEXT CHECK(valid_uuid(project_id)) NOT NULL REFERENCES research_projects(project_id),
    run_id UUID_TEXT CHECK(valid_uuid(run_id)) NOT NULL,
    registered_at UTC_TEXT NOT NULL DEFAULT (utc_now()),
    payload BLOB NOT NULL CHECK (typeof(payload)='blob' AND length(payload) BETWEEN 1 AND 8388608),
    digest TEXT NOT NULL CHECK (digest = sha256_hex(payload)),
    UNIQUE (project_id, run_id)
);

CREATE INDEX research_history ON research_results(project_id, registered_at DESC, result_id);

INSERT INTO catalog_exchanges(code, name) VALUES
    ('bybit', 'Bybit'),
    ('binance', 'Binance'),
    ('okx', 'OKX'),
    ('bitget', 'Bitget'),
    ('gateio', 'Gate.io');
INSERT INTO historical_raw_sources(source_key,source_kind,root_uri,provider,product,provenance)
SELECT 'marketforge.exchange.'||code,'other','urn:marketforge:exchange:'||code,code,'historical_bulk',
 json_object('acquisition_method','exchange_download','provider_relationship','direct_venue')
FROM catalog_exchanges;

CREATE UNIQUE INDEX raw_objects_without_exchange ON historical_raw_objects(scope_key,data_type,source_object_key) WHERE exchange_id IS NULL;

CREATE TRIGGER instrument_canonical_mapping AFTER INSERT ON catalog_instruments BEGIN
    INSERT INTO historical_instrument_authority(namespace,identity_key,definition)
    SELECT 'marketforge:testing:historical:v1',code||'/'||NEW.instrument_type||'/'||NEW.market_category||'/'||NEW.symbol,
           json_object('exchange',code,'instrument_type',NEW.instrument_type,'market_category',NEW.market_category,'symbol',NEW.symbol)
    FROM catalog_exchanges WHERE id=NEW.exchange_id ON CONFLICT(namespace,identity_key) DO NOTHING;
END;

CREATE TRIGGER raw_venue AFTER INSERT ON historical_raw_objects BEGIN
    UPDATE historical_raw_objects SET venue_code=coalesce(NEW.venue_code,(SELECT code FROM catalog_exchanges WHERE id=NEW.exchange_id))
    WHERE id=NEW.id;
    SELECT raise(ABORT,'Missing venue') WHERE (SELECT venue_code FROM historical_raw_objects WHERE id=NEW.id) IS NULL;
    INSERT INTO historical_raw_sources(source_key,source_kind,root_uri,provider,product,provenance)
    SELECT 'marketforge.exchange.'||venue_code,'other','urn:marketforge:exchange:'||venue_code,venue_code,'historical_bulk',
           json_object('acquisition_method','exchange_download','provider_relationship','direct_venue')
    FROM historical_raw_objects WHERE id=NEW.id AND acquisition_method='exchange_download'
    ON CONFLICT(source_key) DO NOTHING;
    UPDATE historical_raw_objects SET raw_source_id=coalesce((
        SELECT id FROM historical_raw_sources WHERE source_key='marketforge.exchange.'||venue_code
        AND root_uri='urn:marketforge:exchange:'||venue_code AND provider=venue_code
    ),raise(ABORT,'Conflicting exchange source provenance'))
    WHERE id=NEW.id AND acquisition_method='exchange_download';
END;
CREATE TRIGGER raw_venue_required BEFORE UPDATE OF venue_code ON historical_raw_objects
WHEN NEW.venue_code IS NULL BEGIN SELECT raise(ABORT,'Missing venue'); END;

CREATE TRIGGER ranking_validate BEFORE UPDATE ON ranking_snapshots
WHEN NEW.status='published' AND NEW.algorithm_version='turnover24h-spotfx-rational80-v2' BEGIN
    SELECT raise(ABORT,'Missing conversion evidence') WHERE EXISTS(
        SELECT 1 FROM ranking_entries WHERE snapshot_id=NEW.id AND position IS NOT NULL
        AND (conversion_id IS NULL OR native_turnover IS NULL OR native_unit IS NULL));
    SELECT raise(ABORT,'Conversion input count disagrees with conversion method') WHERE EXISTS(
        SELECT 1 FROM ranking_conversions c WHERE c.snapshot_id=NEW.id AND
        (SELECT count(*) FROM ranking_conversion_inputs x WHERE x.conversion_id=c.id)<>
        CASE c.method WHEN 'direct' THEN 1 WHEN 'bridged' THEN 2 ELSE 0 END);
END;

CREATE TRIGGER validate_local_binding BEFORE UPDATE OF raw_object_id ON historical_local_archives
WHEN NEW.raw_object_id IS NULL OR NEW.raw_object_id IS NOT coalesce(NEW.remote_archive_id,
    (SELECT raw_object_id FROM historical_raw_interpretations WHERE id=NEW.external_archive_id))
BEGIN SELECT raise(ABORT,'Invalid unified raw object'); END;

CREATE TRIGGER bind_local_INSERT AFTER INSERT ON historical_local_archives BEGIN
    UPDATE historical_local_archives SET raw_object_id=coalesce(NEW.remote_archive_id,
        (SELECT raw_object_id FROM historical_raw_interpretations WHERE id=NEW.external_archive_id),
        raise(ABORT,'Missing unified raw object')) WHERE id=NEW.id;
END;
CREATE TRIGGER stamp_INSERT AFTER INSERT ON ranking_snapshots
WHEN NEW.status='published' BEGIN
    UPDATE ranking_snapshots SET published_at=utc_now() WHERE id=NEW.id;
END;

CREATE TRIGGER bind_local_UPDATE AFTER UPDATE OF remote_archive_id,external_archive_id ON historical_local_archives BEGIN
    UPDATE historical_local_archives SET raw_object_id=coalesce(NEW.remote_archive_id,
        (SELECT raw_object_id FROM historical_raw_interpretations WHERE id=NEW.external_archive_id),
        raise(ABORT,'Missing unified raw object')) WHERE id=NEW.id;
END;
CREATE TRIGGER stamp_UPDATE AFTER UPDATE OF status ON ranking_snapshots
WHEN NEW.status='published' BEGIN
    UPDATE ranking_snapshots SET published_at=utc_now() WHERE id=NEW.id;
END;

CREATE TRIGGER immutable_catalog_metric_observations_UPDATE BEFORE UPDATE ON catalog_metric_observations
WHEN EXISTS(SELECT 1 FROM ranking_snapshots WHERE status='published' AND id IN (
    SELECT snapshot_id FROM ranking_entries WHERE observation_id=OLD.id
    UNION SELECT c.snapshot_id FROM ranking_conversion_inputs x JOIN ranking_conversions c ON c.id=x.conversion_id WHERE x.observation_id=OLD.id))
BEGIN SELECT raise(ABORT,'Record is immutable (append-only)'); END;

CREATE TRIGGER immutable_catalog_metric_observations_DELETE BEFORE DELETE ON catalog_metric_observations
WHEN EXISTS(SELECT 1 FROM ranking_snapshots WHERE status='published' AND id IN (
    SELECT snapshot_id FROM ranking_entries WHERE observation_id=OLD.id
    UNION SELECT c.snapshot_id FROM ranking_conversion_inputs x JOIN ranking_conversions c ON c.id=x.conversion_id WHERE x.observation_id=OLD.id))
BEGIN SELECT raise(ABORT,'Record is immutable (append-only)'); END;

CREATE TRIGGER immutable_ranking_snapshots_UPDATE BEFORE UPDATE ON ranking_snapshots
WHEN OLD.status='published' AND OLD.published_at IS NOT NULL
BEGIN SELECT raise(ABORT,'Record is immutable (append-only)'); END;

CREATE TRIGGER immutable_ranking_snapshots_DELETE BEFORE DELETE ON ranking_snapshots
WHEN OLD.status='published' AND maintenance_target() IS NOT OLD.id
BEGIN SELECT raise(ABORT,'Record is immutable (append-only)'); END;

CREATE TRIGGER immutable_ranking_entries_UPDATE BEFORE UPDATE ON ranking_entries
WHEN EXISTS(SELECT 1 FROM ranking_snapshots WHERE status='published' AND id IN (NEW.snapshot_id,OLD.snapshot_id))
BEGIN SELECT raise(ABORT,'Record is immutable (append-only)'); END;

CREATE TRIGGER immutable_ranking_entries_DELETE BEFORE DELETE ON ranking_entries
WHEN EXISTS(SELECT 1 FROM ranking_snapshots WHERE status='published' AND id IN (OLD.snapshot_id)) AND maintenance_target() IS NOT OLD.snapshot_id
BEGIN SELECT raise(ABORT,'Record is immutable (append-only)'); END;

CREATE TRIGGER immutable_ranking_entries_INSERT BEFORE INSERT ON ranking_entries
WHEN EXISTS(SELECT 1 FROM ranking_snapshots WHERE status='published' AND id IN (NEW.snapshot_id))
BEGIN SELECT raise(ABORT,'Record is immutable (append-only)'); END;

CREATE TRIGGER immutable_ranking_conversions_UPDATE BEFORE UPDATE ON ranking_conversions
WHEN EXISTS(SELECT 1 FROM ranking_snapshots WHERE status='published' AND id IN (NEW.snapshot_id,OLD.snapshot_id))
BEGIN SELECT raise(ABORT,'Record is immutable (append-only)'); END;

CREATE TRIGGER immutable_ranking_conversions_DELETE BEFORE DELETE ON ranking_conversions
WHEN EXISTS(SELECT 1 FROM ranking_snapshots WHERE status='published' AND id IN (OLD.snapshot_id)) AND maintenance_target() IS NOT OLD.snapshot_id
BEGIN SELECT raise(ABORT,'Record is immutable (append-only)'); END;

CREATE TRIGGER immutable_ranking_conversions_INSERT BEFORE INSERT ON ranking_conversions
WHEN EXISTS(SELECT 1 FROM ranking_snapshots WHERE status='published' AND id IN (NEW.snapshot_id))
BEGIN SELECT raise(ABORT,'Record is immutable (append-only)'); END;

CREATE TRIGGER immutable_ranking_conversion_inputs_UPDATE BEFORE UPDATE ON ranking_conversion_inputs
WHEN EXISTS(SELECT 1 FROM ranking_snapshots WHERE status='published' AND id IN ((SELECT snapshot_id FROM ranking_conversions WHERE id=NEW.conversion_id),(SELECT snapshot_id FROM ranking_conversions WHERE id=OLD.conversion_id)))
BEGIN SELECT raise(ABORT,'Record is immutable (append-only)'); END;

CREATE TRIGGER immutable_ranking_conversion_inputs_DELETE BEFORE DELETE ON ranking_conversion_inputs
WHEN EXISTS(SELECT 1 FROM ranking_snapshots WHERE status='published' AND id IN ((SELECT snapshot_id FROM ranking_conversions WHERE id=OLD.conversion_id))) AND maintenance_target() IS NOT (SELECT snapshot_id FROM ranking_conversions WHERE id=OLD.conversion_id)
BEGIN SELECT raise(ABORT,'Record is immutable (append-only)'); END;

CREATE TRIGGER immutable_ranking_conversion_inputs_INSERT BEFORE INSERT ON ranking_conversion_inputs
WHEN EXISTS(SELECT 1 FROM ranking_snapshots WHERE status='published' AND id IN ((SELECT snapshot_id FROM ranking_conversions WHERE id=NEW.conversion_id)))
BEGIN SELECT raise(ABORT,'Record is immutable (append-only)'); END;

CREATE TRIGGER immutable_historical_specification_evidence_UPDATE BEFORE UPDATE ON historical_specification_evidence
WHEN OLD.id IS NOT NEW.id OR OLD.namespace IS NOT NEW.namespace OR OLD.instrument_id IS NOT NEW.instrument_id OR OLD.fingerprint IS NOT NEW.fingerprint OR OLD.definition IS NOT NEW.definition OR OLD.evidence_kind IS NOT NEW.evidence_kind OR OLD.policy_version IS NOT NEW.policy_version OR OLD.source_instrument_id IS NOT NEW.source_instrument_id OR OLD.source_observation_id IS NOT NEW.source_observation_id OR OLD.source_observed_at IS NOT NEW.source_observed_at OR OLD.created_at IS NOT NEW.created_at
BEGIN SELECT raise(ABORT,'Record is immutable (append-only)'); END;

CREATE TRIGGER immutable_historical_specification_evidence_DELETE BEFORE DELETE ON historical_specification_evidence
BEGIN SELECT raise(ABORT,'Record is immutable (append-only)'); END;

CREATE TRIGGER immutable_historical_family_membership_evidence_UPDATE BEFORE UPDATE ON historical_family_membership_evidence
WHEN OLD.id IS NOT NEW.id OR OLD.family_id IS NOT NEW.family_id OR OLD.namespace IS NOT NEW.namespace OR OLD.instrument_id IS NOT NEW.instrument_id OR OLD.method IS NOT NEW.method OR OLD.fingerprint IS NOT NEW.fingerprint OR OLD.definition IS NOT NEW.definition OR OLD.created_at IS NOT NEW.created_at
BEGIN SELECT raise(ABORT,'Record is immutable (append-only)'); END;

CREATE TRIGGER immutable_historical_family_membership_evidence_DELETE BEFORE DELETE ON historical_family_membership_evidence
BEGIN SELECT raise(ABORT,'Record is immutable (append-only)'); END;

CREATE TRIGGER immutable_historical_archive_identity_evidence_UPDATE BEFORE UPDATE ON historical_archive_identity_evidence
WHEN OLD.id IS NOT NEW.id OR OLD.local_archive_id IS NOT NEW.local_archive_id OR OLD.input_sha256 IS NOT NEW.input_sha256 OR OLD.profile_fingerprint IS NOT NEW.profile_fingerprint OR OLD.policy_version IS NOT NEW.policy_version OR OLD.definition IS NOT NEW.definition OR OLD.created_at IS NOT NEW.created_at
BEGIN SELECT raise(ABORT,'Record is immutable (append-only)'); END;

CREATE TRIGGER immutable_historical_archive_identity_evidence_DELETE BEFORE DELETE ON historical_archive_identity_evidence
BEGIN SELECT raise(ABORT,'Record is immutable (append-only)'); END;

CREATE TRIGGER immutable_research_projects_UPDATE BEFORE UPDATE ON research_projects
BEGIN SELECT raise(ABORT,'Record is immutable (append-only)'); END;

CREATE TRIGGER immutable_research_projects_DELETE BEFORE DELETE ON research_projects
BEGIN SELECT raise(ABORT,'Record is immutable (append-only)'); END;

CREATE TRIGGER immutable_research_results_UPDATE BEFORE UPDATE ON research_results
BEGIN SELECT raise(ABORT,'Record is immutable (append-only)'); END;

CREATE TRIGGER immutable_research_results_DELETE BEFORE DELETE ON research_results
BEGIN SELECT raise(ABORT,'Record is immutable (append-only)'); END;
