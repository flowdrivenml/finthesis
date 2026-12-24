//! Persistent job fields used by Forge and by the Engine when reopening evidence.
//!
//! The spellings are part of the serialized, fingerprinted format. Renaming a
//! field would change how existing jobs are verified or grouped into streams.
//! The allocation domain likewise pins concrete instrument IDs across upgrades.

pub const SOURCE: &str = "marketforge_source";
pub const PROFILE: &str = "marketforge_profile";
pub const TRADE_IDENTITY: &str = "marketforge_trade_identity";
pub const FEEDS: &str = "marketforge_feeds";
pub const TRADE_INSTRUMENT: &str = "marketforge_trade_instrument";
/// Set for imported layouts: the clean step already kept one instrument only.
pub const TRADE_ONE_INSTRUMENT: &str = "finthesis_one_instrument";
pub const TRADE_JSONL: &str = "marketforge_trade_jsonl";
pub const SUBMISSION_SHA256: &str = "marketforge_submission_sha256";
pub const INSTRUMENT_NAMESPACE: &str = "/marketforge_source/instrument_namespace";
pub const ALLOCATION_DOMAIN: &str = "marketforge-concrete-id-sha256-62-v1";
pub const ALLOCATION_STRATEGY: &str =
    "marketforge-concrete-id-sha256-62-v1; exact catalog overrides";
pub const MERGE_IDENTITY: &str = "marketforge:historical:merge:v1";
