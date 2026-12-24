CREATE EXTENSION IF NOT EXISTS postgis;
ALTER TABLE licence_boundaries ADD COLUMN IF NOT EXISTS geom geometry(Geometry,4326);
CREATE INDEX IF NOT EXISTS licence_boundaries_geom_idx ON licence_boundaries USING GIST (geom)
