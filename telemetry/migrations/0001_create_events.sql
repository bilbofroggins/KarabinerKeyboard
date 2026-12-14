-- One row per event the app sends (see src/event.js for what each field may
-- hold). Nothing from the request itself, such as the IP address, is stored.
CREATE TABLE events (
  id INTEGER PRIMARY KEY,
  -- UTC, as 'YYYY-MM-DD HH:MM:SS', so it compares with datetime('now', ...)
  received_at TEXT NOT NULL DEFAULT (datetime('now')),
  anonymous_id TEXT NOT NULL,
  event TEXT NOT NULL,
  architecture TEXT NOT NULL,
  macos_version TEXT NOT NULL,
  app_version TEXT NOT NULL
);

CREATE INDEX events_received_at ON events (received_at);
