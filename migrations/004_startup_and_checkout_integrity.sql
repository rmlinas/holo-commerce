CREATE TABLE app_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE UNIQUE INDEX orders_quote_id_unique ON orders(quote_id);
INSERT INTO app_metadata(key, value)
SELECT 'telegram_replay_upgrade_at', strftime('%s','now')
WHERE EXISTS (
    SELECT 1 FROM telegram_replays WHERE init_hash NOT LIKE 'update:%'
);
