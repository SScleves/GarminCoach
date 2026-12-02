-- Phase 4/5: coach conversation log, meal estimates, golf rounds.

-- What the bot said and what triggered it. Gives the coach a short memory of the
-- current exchange and lets you audit what was sent.
CREATE TABLE chat_log (
    id    bigserial PRIMARY KEY,
    ts    timestamptz NOT NULL DEFAULT now(),
    role  text NOT NULL,          -- 'user' | 'bot'
    kind  text NOT NULL,          -- journal | brief | weekly | ask | skill:<name> | meal | golf
    text  text NOT NULL
);
CREATE INDEX chat_log_ts_idx ON chat_log (ts);

-- Meal estimates from a photo or /meal text. Every number is a model estimate.
CREATE TABLE meals (
    id          bigserial PRIMARY KEY,
    ts          timestamptz NOT NULL DEFAULT now(),
    entry_date  date NOT NULL,
    source      text NOT NULL,    -- photo | text
    description text,
    kcal        integer,
    kcal_low    integer,
    kcal_high   integer,
    protein_g   integer,
    carbs_g     integer,
    fat_g       integer
);
CREATE INDEX meals_date_idx ON meals (entry_date);

-- One row per golf round, typed into Telegram after the round. Everything except the
-- date and score is optional; a missing number stays NULL and is left out of averages.
CREATE TABLE golf_rounds (
    id                  bigserial PRIMARY KEY,
    ts                  timestamptz NOT NULL DEFAULT now(),
    played_on           date NOT NULL,
    course              text,
    holes               integer NOT NULL DEFAULT 18,
    score               integer NOT NULL,
    par                 integer,
    putts               integer,
    fairways_hit        integer,
    fairways_possible   integer,
    greens_in_reg       integer,
    penalties           integer,
    three_putts         integer,
    up_and_downs        integer,
    up_and_down_tries   integer,
    course_rating       numeric(4,1),
    slope               integer,
    hole_scores         jsonb,      -- [5,4,6,...] when given
    hole_pars           jsonb,      -- [4,3,5,...] when given
    hole_putts          jsonb,      -- [2,1,3,...] when given
    differential        numeric(4,1),  -- (113 / slope) x (score - course rating); 9 holes are not converted
    index_estimate      numeric(4,1),  -- handicap index estimate after this round (WHS table, gross scores)
    notes               text,
    source_text         text
);
CREATE INDEX golf_rounds_date_idx ON golf_rounds (played_on);

-- Typical numbers per handicap level, from Shot Scope's "Strokes Gained" ebook
-- (https://shotscope.com/ebook/Strokes_Gained.pdf, undated, around 2020). Per 18 holes.
CREATE TABLE golf_benchmarks (
    handicap        integer PRIMARY KEY,
    score_to_par    numeric(4,1),
    fairways_pct    integer,
    gir_pct         integer,
    up_and_down_pct integer,
    putts           numeric(3,1),
    penalties       numeric(3,2)
);
INSERT INTO golf_benchmarks VALUES
    (0, 0.8, 50, 61, 47, 29.4, 0.56), (5, 6.3, 48, 44, 41, 30.2, 0.91),
    (10, 10.9, 49, 36, 31, 31.2, 1.62), (15, 17.4, 48, 24, 21, 33.1, 2.45),
    (20, 21.7, 46, 17, 20, 33.1, 3.03), (25, 29.0, 46, 10, 18, 33.8, 4.67);
