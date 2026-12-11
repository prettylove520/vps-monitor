CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE sites (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  provider TEXT NOT NULL,
  options TEXT NOT NULL,
  interval INTEGER NOT NULL,
  proxy TEXT NOT NULL DEFAULT '',
  enabled INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL DEFAULT 'pending',
  failures INTEGER NOT NULL DEFAULT 0,
  alerted INTEGER NOT NULL DEFAULT 0,
  last_error TEXT NOT NULL DEFAULT '',
  last_check REAL,
  last_ok REAL,
  next_check REAL NOT NULL DEFAULT 0,
  revision INTEGER NOT NULL DEFAULT 1,
  created REAL NOT NULL
);
CREATE INDEX idx_sites_due ON sites(enabled, next_check);

CREATE TABLE snapshots (
  site_id INTEGER PRIMARY KEY REFERENCES sites(id) ON DELETE CASCADE,
  products TEXT NOT NULL,
  updated REAL NOT NULL
);

CREATE TABLE stock_events (
  id INTEGER PRIMARY KEY,
  site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
  product_key TEXT NOT NULL,
  kind TEXT NOT NULL,
  product TEXT NOT NULL,
  created REAL NOT NULL
);
CREATE INDEX idx_stock_events_site ON stock_events(site_id, id);

CREATE TABLE watches (
  id INTEGER PRIMARY KEY,
  site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  rule TEXT NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 1,
  created REAL NOT NULL
);
CREATE INDEX idx_watches_site ON watches(site_id);

CREATE TABLE watch_state (
  watch_id INTEGER NOT NULL REFERENCES watches(id) ON DELETE CASCADE,
  product_key TEXT NOT NULL,
  hit INTEGER NOT NULL,
  PRIMARY KEY (watch_id, product_key)
);

CREATE TABLE orders (
  id INTEGER PRIMARY KEY,
  watch_id INTEGER REFERENCES watches(id) ON DELETE SET NULL,
  site_id INTEGER REFERENCES sites(id) ON DELETE SET NULL,
  product_key TEXT NOT NULL,
  status TEXT NOT NULL,
  message TEXT NOT NULL DEFAULT '',
  invoice_url TEXT NOT NULL DEFAULT '',
  created REAL NOT NULL,
  finished REAL
);
CREATE INDEX idx_orders_watch ON orders(watch_id, status);

CREATE TABLE channels (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,
  name TEXT NOT NULL,
  config TEXT NOT NULL,
  events TEXT NOT NULL DEFAULT '[]',
  enabled INTEGER NOT NULL DEFAULT 1,
  created REAL NOT NULL
);

CREATE TABLE outbox (
  id INTEGER PRIMARY KEY,
  channel_id INTEGER NOT NULL REFERENCES channels(id) ON DELETE CASCADE,
  event TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  attempts INTEGER NOT NULL DEFAULT 0,
  next_try REAL NOT NULL,
  error TEXT NOT NULL DEFAULT '',
  created REAL NOT NULL
);
CREATE INDEX idx_outbox_due ON outbox(status, next_try);

CREATE TABLE logs (
  id INTEGER PRIMARY KEY,
  site_id INTEGER REFERENCES sites(id) ON DELETE SET NULL,
  level TEXT NOT NULL,
  message TEXT NOT NULL,
  created REAL NOT NULL
);
CREATE INDEX idx_logs_site ON logs(site_id, id);

CREATE TABLE sessions (token_hash TEXT PRIMARY KEY, csrf TEXT NOT NULL, expires REAL NOT NULL);
CREATE TABLE login_attempts (ip TEXT PRIMARY KEY, count INTEGER NOT NULL, until REAL NOT NULL);
