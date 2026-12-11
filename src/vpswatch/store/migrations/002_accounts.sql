-- Merchant accounts for order locking, one per site. `data` is encrypted JSON: username, password, cookies.
CREATE TABLE accounts (
  site_id INTEGER PRIMARY KEY REFERENCES sites(id) ON DELETE CASCADE,
  data TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'unchecked',  -- unchecked, ok, error
  last_error TEXT NOT NULL DEFAULT '',
  checked REAL,
  updated REAL NOT NULL
);
ALTER TABLE orders ADD COLUMN total TEXT NOT NULL DEFAULT '';
ALTER TABLE orders ADD COLUMN dry_run INTEGER NOT NULL DEFAULT 0;
