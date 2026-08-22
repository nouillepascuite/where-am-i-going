-- Tracks the last auth-level sync failure (e.g. expired Testing-mode Gmail
-- refresh token) so it can be surfaced in the UI instead of only showing up
-- transiently on the sync button or silently in server logs.
ALTER TABLE oauth_tokens
    ADD COLUMN last_sync_error    TEXT,
    ADD COLUMN last_sync_error_at TIMESTAMPTZ;
