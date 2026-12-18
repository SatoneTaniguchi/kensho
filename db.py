import sqlite3
SCHEMA = """
CREATE TABLE IF NOT EXISTS campaigns(
  id TEXT PRIMARY KEY, koubo_url TEXT, title TEXT, sponsor TEXT,
  deadline TEXT, entry_url TEXT, no_signup INTEGER,
  status TEXT DEFAULT 'new',   -- new / approved / skipped / entered / failed
  note TEXT DEFAULT '', updated TEXT DEFAULT CURRENT_TIMESTAMP);
"""
def connect(path="kensho.db"):
    c = sqlite3.connect(path); c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    cols = [r[1] for r in c.execute("PRAGMA table_info(campaigns)")]
    if "priority" not in cols: c.execute("ALTER TABLE campaigns ADD COLUMN priority INTEGER DEFAULT 0")
    if "answers" not in cols: c.execute("ALTER TABLE campaigns ADD COLUMN answers TEXT DEFAULT '[]'")
    if "rev" not in cols: c.execute("ALTER TABLE campaigns ADD COLUMN rev INTEGER DEFAULT 0")
    return c
