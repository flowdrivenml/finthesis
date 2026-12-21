-- Index complete exchange archive lookup by the selected market and native identity.
-- The local copy joins by local_archives_remote_idx. Preserve immutable observations.
CREATE INDEX metadata_remote_scope ON historical_raw_objects(
    exchange_id, scope_json->>'market_category', scope_json->>'scope_identifier', start_at
) WHERE acquisition_method='exchange_download';

-- Native family names may differ from the dated symbol prefix.
CREATE INDEX metadata_native_family ON catalog_instrument_api_raw(
    raw_json->>'instFamily', instrument_id
) WHERE raw_json->>'instFamily' IS NOT NULL;
