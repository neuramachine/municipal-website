-- Separate, read-only serving database for /ask. JSON preserves the reviewed
-- records losslessly; keys and relationships remain directly queryable in SQL.
PRAGMA foreign_keys = ON;
CREATE TABLE metadata (key TEXT PRIMARY KEY, value_json TEXT NOT NULL CHECK(json_valid(value_json)));
CREATE TABLE source_artifacts (path TEXT PRIMARY KEY, sha256 TEXT NOT NULL, content TEXT NOT NULL CHECK(json_valid(content)));
CREATE TABLE municipalities (id TEXT PRIMARY KEY, name_he TEXT, position INTEGER NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload)));
CREATE TABLE documents (id TEXT PRIMARY KEY, municipality_id TEXT NOT NULL REFERENCES municipalities(id), original_path TEXT NOT NULL, sha256 TEXT NOT NULL);
CREATE TABLE meetings (id TEXT PRIMARY KEY, municipality_id TEXT NOT NULL REFERENCES municipalities(id), date TEXT, position INTEGER NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload)));
CREATE TABLE items (id TEXT PRIMARY KEY, municipality_id TEXT NOT NULL REFERENCES municipalities(id), document_id TEXT NOT NULL REFERENCES documents(id), meeting_id TEXT NOT NULL REFERENCES meetings(id), date TEXT, title_he TEXT NOT NULL, summary_he TEXT NOT NULL, status TEXT NOT NULL, source_order INTEGER NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload)), UNIQUE(id, municipality_id));
CREATE INDEX items_city_date ON items(municipality_id, date, source_order);
CREATE TABLE claims (id TEXT PRIMARY KEY, item_id TEXT NOT NULL REFERENCES items(id), position INTEGER NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload)));
CREATE TABLE evidence (id TEXT PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(id), quote_he TEXT, primary_page INTEGER, position INTEGER NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload)));
CREATE TABLE evidence_pages (evidence_id TEXT NOT NULL REFERENCES evidence(id), page INTEGER NOT NULL CHECK(page>0), image_path TEXT NOT NULL, sha256 TEXT NOT NULL, locator_json TEXT NOT NULL CHECK(json_valid(locator_json)), PRIMARY KEY(evidence_id,page));
CREATE TABLE evidence_regions (evidence_id TEXT NOT NULL, page INTEGER NOT NULL, regions_json TEXT NOT NULL CHECK(json_valid(regions_json)), PRIMARY KEY(evidence_id,page), FOREIGN KEY(evidence_id,page) REFERENCES evidence_pages(evidence_id,page));
CREATE TABLE item_evidence (item_id TEXT REFERENCES items(id), evidence_id TEXT REFERENCES evidence(id), PRIMARY KEY(item_id,evidence_id));
CREATE TABLE claim_evidence (claim_id TEXT REFERENCES claims(id), evidence_id TEXT REFERENCES evidence(id), PRIMARY KEY(claim_id,evidence_id));
CREATE TABLE topics (id TEXT PRIMARY KEY, parent_id TEXT REFERENCES topics(id) DEFERRABLE INITIALLY DEFERRED, municipality_id TEXT REFERENCES municipalities(id), label_he TEXT NOT NULL, position INTEGER NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload)));
CREATE INDEX topics_parent ON topics(parent_id);
CREATE TABLE topic_assignments (id TEXT PRIMARY KEY, item_id TEXT NOT NULL REFERENCES items(id), position INTEGER NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload)));
CREATE TABLE item_topics (item_id TEXT REFERENCES items(id), topic_id TEXT REFERENCES topics(id), PRIMARY KEY(item_id,topic_id));
CREATE TABLE uncertainties (id TEXT PRIMARY KEY, item_id TEXT REFERENCES items(id), position INTEGER NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload)));
CREATE TABLE chronicles (id TEXT PRIMARY KEY, municipality_id TEXT NOT NULL REFERENCES municipalities(id), title_he TEXT NOT NULL, position INTEGER NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload)), UNIQUE(id,municipality_id));
CREATE TABLE chronicle_events (chronicle_id TEXT NOT NULL, event_id TEXT NOT NULL, item_id TEXT NOT NULL, municipality_id TEXT NOT NULL, date TEXT, record_kind TEXT NOT NULL, position INTEGER NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload)), PRIMARY KEY(chronicle_id,event_id), FOREIGN KEY(chronicle_id,municipality_id) REFERENCES chronicles(id,municipality_id), FOREIGN KEY(item_id,municipality_id) REFERENCES items(id,municipality_id));
CREATE TABLE connections (kind TEXT NOT NULL CHECK(kind IN ('decision','additional','entity')), id TEXT NOT NULL, municipality_id TEXT NOT NULL, left_item_id TEXT NOT NULL, right_item_id TEXT NOT NULL, position INTEGER NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload)), PRIMARY KEY(kind,id), CHECK(left_item_id<>right_item_id), FOREIGN KEY(left_item_id,municipality_id) REFERENCES items(id,municipality_id), FOREIGN KEY(right_item_id,municipality_id) REFERENCES items(id,municipality_id));
CREATE INDEX connections_left ON connections(municipality_id,left_item_id);
CREATE INDEX connections_right ON connections(municipality_id,right_item_id);
CREATE TABLE connection_relations (connection_kind TEXT NOT NULL, connection_id TEXT NOT NULL, position INTEGER NOT NULL, relation TEXT NOT NULL, level TEXT NOT NULL, reason_he TEXT NOT NULL, limits_he TEXT NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload)), PRIMARY KEY(connection_kind,connection_id,position), FOREIGN KEY(connection_kind,connection_id) REFERENCES connections(kind,id));
CREATE TABLE connection_evidence (connection_kind TEXT NOT NULL, connection_id TEXT NOT NULL, evidence_id TEXT NOT NULL REFERENCES evidence(id), PRIMARY KEY(connection_kind,connection_id,evidence_id), FOREIGN KEY(connection_kind,connection_id) REFERENCES connections(kind,id));
CREATE TABLE connection_groups (id TEXT PRIMARY KEY, municipality_id TEXT NOT NULL REFERENCES municipalities(id), position INTEGER NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload)));
CREATE TABLE group_items (group_id TEXT REFERENCES connection_groups(id), item_id TEXT REFERENCES items(id), PRIMARY KEY(group_id,item_id));
CREATE TABLE entities (id TEXT PRIMARY KEY, municipality_id TEXT NOT NULL REFERENCES municipalities(id), kind TEXT NOT NULL, name_he TEXT NOT NULL, position INTEGER NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload)), UNIQUE(id,municipality_id));
CREATE TABLE entity_occurrences (entity_id TEXT NOT NULL, item_id TEXT NOT NULL, municipality_id TEXT NOT NULL, role_he TEXT NOT NULL, position INTEGER NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload)), PRIMARY KEY(entity_id,item_id), FOREIGN KEY(entity_id,municipality_id) REFERENCES entities(id,municipality_id), FOREIGN KEY(item_id,municipality_id) REFERENCES items(id,municipality_id));
CREATE TABLE connection_entities (connection_kind TEXT NOT NULL, connection_id TEXT NOT NULL, entity_id TEXT NOT NULL REFERENCES entities(id), PRIMARY KEY(connection_kind,connection_id,entity_id), FOREIGN KEY(connection_kind,connection_id) REFERENCES connections(kind,id));
CREATE TABLE hebrew_copy (section TEXT NOT NULL, record_key TEXT NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload)), PRIMARY KEY(section,record_key));
-- A source view supports one exact item summary or one reported prior stage.
-- Evidence may span several passages/pages of that same original document.
CREATE UNIQUE INDEX items_document_key ON items(id,document_id);
CREATE UNIQUE INDEX evidence_document_key ON evidence(id,document_id);
CREATE TABLE item_source_views (id TEXT PRIMARY KEY, item_id TEXT NOT NULL, document_id TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('record','reported_prior_event')), text_he TEXT NOT NULL, position INTEGER NOT NULL, payload TEXT NOT NULL CHECK(json_valid(payload)), UNIQUE(id,document_id), FOREIGN KEY(item_id,document_id) REFERENCES items(id,document_id));
CREATE TABLE item_source_passages (view_id TEXT NOT NULL, position INTEGER NOT NULL, document_id TEXT NOT NULL, evidence_id TEXT NOT NULL, page INTEGER NOT NULL, quote_he TEXT NOT NULL, regions_json TEXT NOT NULL CHECK(json_valid(regions_json)), payload TEXT NOT NULL CHECK(json_valid(payload)), PRIMARY KEY(view_id,position), FOREIGN KEY(view_id,document_id) REFERENCES item_source_views(id,document_id), FOREIGN KEY(evidence_id,document_id) REFERENCES evidence(id,document_id), FOREIGN KEY(evidence_id,page) REFERENCES evidence_pages(evidence_id,page));
