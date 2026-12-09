PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS locations (
  place_id TEXT PRIMARY KEY,
  municipality_id TEXT NOT NULL,
  source_name_he TEXT NOT NULL,
  source_kind TEXT NOT NULL,
  source_fingerprint TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'unresolved',
  provider TEXT,
  provider_id TEXT,
  provider_ids_json TEXT,
  reference_kind TEXT,
  reference_name_he TEXT,
  context_radius_m REAL,
  longitude REAL, latitude REAL, itm_x REAL, itm_y REAL,
  limit_he TEXT NOT NULL DEFAULT '',
  review_id TEXT,
  checked_at REAL,
  expires_at REAL,
  retry_after REAL,
  read_count INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS locations_municipality ON locations(municipality_id, status);
CREATE TABLE IF NOT EXISTS lookup_cache (
  provider TEXT NOT NULL,
  municipality_id TEXT NOT NULL,
  query TEXT NOT NULL,
  status TEXT NOT NULL,
  payload_json TEXT,
  checked_at REAL NOT NULL,
  expires_at REAL NOT NULL,
  hit_count INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (provider, municipality_id, query)
);
CREATE TABLE IF NOT EXISTS coordinate_cache (
  source_crs INTEGER NOT NULL, x REAL NOT NULL, y REAL NOT NULL,
  target_crs INTEGER NOT NULL, target_x REAL NOT NULL, target_y REAL NOT NULL,
  PRIMARY KEY(source_crs, x, y, target_crs)
);
CREATE TABLE IF NOT EXISTS lookup_attempts (
  id INTEGER PRIMARY KEY,
  provider TEXT NOT NULL, municipality_id TEXT NOT NULL,
  query TEXT NOT NULL, attempted_at REAL NOT NULL, status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS location_reviews (
  place_id TEXT PRIMARY KEY,
  initial_json TEXT NOT NULL,
  independent_json TEXT,
  adjudication_json TEXT,
  result TEXT,
  final_json TEXT,
  evidence_json TEXT NOT NULL
);

-- Search leads are admitted only with independent source review. The saved
-- result and every displayed coordinate still come from GovMap itself.
CREATE TABLE IF NOT EXISTS lookup_aliases (
  municipality_id TEXT NOT NULL,
  source_query TEXT NOT NULL,
  target_query TEXT NOT NULL,
  place_id TEXT NOT NULL,
  review_id TEXT NOT NULL,
  evidence_json TEXT NOT NULL,
  PRIMARY KEY(municipality_id,source_query,target_query,place_id)
);

CREATE TABLE IF NOT EXISTS review_history (
  place_id TEXT NOT NULL,
  review_round TEXT NOT NULL,
  record_json TEXT NOT NULL,
  PRIMARY KEY(place_id,review_round)
);
