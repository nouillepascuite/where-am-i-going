-- Keep only the most recent row per (user_id, confirmation_code) before
-- enforcing uniqueness going forward. (created_at, id) as the tiebreaker
-- guarantees a strict order even in the vanishingly unlikely case of two
-- rows sharing a created_at timestamp.
DELETE FROM bookings a
USING bookings b
WHERE a.user_id = b.user_id
  AND a.confirmation_code = b.confirmation_code
  AND a.confirmation_code IS NOT NULL
  AND (a.created_at, a.id) < (b.created_at, b.id);

-- Partial index: only enforced when a confirmation_code exists, so
-- bookings without one (many legitimate ones won't have a code) are
-- never treated as duplicates of each other.
CREATE UNIQUE INDEX bookings_user_confirmation_code_idx
ON bookings (user_id, confirmation_code)
WHERE confirmation_code IS NOT NULL;
