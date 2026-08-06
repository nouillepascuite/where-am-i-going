-- A booking can have a distinct destination from its location_name (e.g. a
-- flight's departure vs. arrival airport) - all nullable, since most
-- categories (hotel, restaurant, concert...) only ever have one place.
ALTER TABLE bookings
    ADD COLUMN destination_name TEXT,
    ADD COLUMN destination_lat  DOUBLE PRECISION,
    ADD COLUMN destination_lng  DOUBLE PRECISION;
