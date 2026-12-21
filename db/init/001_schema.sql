CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE dataset_meta (
    id bigserial PRIMARY KEY,
    source text NOT NULL,
    url text,
    licence text,
    retrieved_at timestamptz NOT NULL DEFAULT now(),
    source_date date,
    version text,
    UNIQUE (source, version)
);

CREATE TABLE district (
    id serial PRIMARY KEY,
    name text NOT NULL UNIQUE,
    geom geometry(MultiPolygon, 32635) NOT NULL,
    pop_total integer,
    pop_child integer
);

CREATE INDEX district_geom_idx ON district USING GIST (geom);

CREATE TABLE playground (
    id bigserial PRIMARY KEY,
    source_id text NOT NULL UNIQUE,
    district_id integer REFERENCES district(id),
    geom geometry(Point, 32635) NOT NULL,
    attributes jsonb NOT NULL DEFAULT '{}'::jsonb,
    source text NOT NULL,
    source_date date,
    data_origin text NOT NULL DEFAULT 'real',
    owner text,
    ownership text,
    area_m2 double precision,
    age_groups text[],
    equipment jsonb,
    CONSTRAINT playground_data_origin_chk CHECK (data_origin IN ('real', 'derived', 'assumed', 'scenario')),
    CONSTRAINT playground_area_chk CHECK (area_m2 IS NULL OR area_m2 >= 0)
);

CREATE INDEX playground_geom_idx ON playground USING GIST (geom);
CREATE INDEX playground_district_idx ON playground (district_id);

CREATE TABLE pop_cell (
    id bigserial PRIMARY KEY,
    geom geometry(Point, 32635) NOT NULL,
    pop_total double precision NOT NULL DEFAULT 0,
    pop_child_0_14 double precision NOT NULL DEFAULT 0,
    district_id integer REFERENCES district(id),
    source text NOT NULL,
    CONSTRAINT pop_cell_values_chk CHECK (pop_total >= 0 AND pop_child_0_14 >= 0)
);

CREATE INDEX pop_cell_geom_idx ON pop_cell USING GIST (geom);
CREATE INDEX pop_cell_district_idx ON pop_cell (district_id);

CREATE TABLE isochrone (
    playground_id bigint NOT NULL REFERENCES playground(id) ON DELETE CASCADE,
    minutes smallint NOT NULL CHECK (minutes IN (5, 10, 15)),
    geom geometry(MultiPolygon, 32635) NOT NULL,
    PRIMARY KEY (playground_id, minutes)
);

CREATE INDEX isochrone_geom_idx ON isochrone USING GIST (geom);
CREATE INDEX isochrone_minutes_idx ON isochrone (minutes);

CREATE TABLE access (
    cell_id bigint NOT NULL REFERENCES pop_cell(id) ON DELETE CASCADE,
    playground_id bigint NOT NULL REFERENCES playground(id) ON DELETE CASCADE,
    minutes smallint NOT NULL CHECK (minutes IN (5, 10, 15)),
    PRIMARY KEY (cell_id, playground_id)
);

CREATE INDEX access_playground_minutes_idx ON access (playground_id, minutes);
CREATE INDEX access_minutes_cell_idx ON access (minutes, cell_id);

CREATE TABLE candidate (
    id bigserial PRIMARY KEY,
    geom geometry(Point, 32635) NOT NULL,
    origin text NOT NULL DEFAULT 'derived',
    attributes jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX candidate_geom_idx ON candidate USING GIST (geom);

CREATE TABLE candidate_access (
    candidate_id bigint NOT NULL REFERENCES candidate(id) ON DELETE CASCADE,
    cell_id bigint NOT NULL REFERENCES pop_cell(id) ON DELETE CASCADE,
    minutes smallint NOT NULL CHECK (minutes IN (5, 10, 15)),
    PRIMARY KEY (candidate_id, cell_id)
);

CREATE INDEX candidate_access_minutes_cell_idx ON candidate_access (minutes, cell_id);
CREATE INDEX candidate_access_cell_idx ON candidate_access (cell_id);

CREATE TABLE scenario (
    id bigserial PRIMARY KEY,
    name text NOT NULL,
    params jsonb NOT NULL DEFAULT '{}'::jsonb,
    result jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE scenario_change (
    id bigserial PRIMARY KEY,
    scenario_id bigint NOT NULL REFERENCES scenario(id) ON DELETE CASCADE,
    change_type text NOT NULL CHECK (change_type IN ('add', 'remove', 'close')),
    playground_id bigint REFERENCES playground(id),
    geom geometry(Point, 32635),
    label text,
    CONSTRAINT scenario_change_target_chk CHECK (
        (change_type = 'add' AND geom IS NOT NULL)
        OR (change_type IN ('remove', 'close') AND playground_id IS NOT NULL)
    )
);

CREATE INDEX scenario_change_scenario_idx ON scenario_change (scenario_id);

CREATE TABLE kpi_baseline (
    scope text NOT NULL,
    minutes smallint NOT NULL CHECK (minutes IN (5, 10, 15)),
    covered_pop double precision NOT NULL,
    covered_child double precision NOT NULL,
    share double precision,
    PRIMARY KEY (scope, minutes)
);
