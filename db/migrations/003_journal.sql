-- Phase 3: journal written by the telegram-bot service.

CREATE TABLE journal_entries (
    id          bigserial PRIMARY KEY,
    ts          timestamptz NOT NULL DEFAULT now(),
    -- The day the entry is about. Messages before 05:00 count as the previous day.
    entry_date  date NOT NULL,
    -- 'text' = a typed message, tagged by the model. 'checkin' = yes/no buttons, never sent to the model.
    source      text NOT NULL DEFAULT 'text',
    text        text,
    -- {"behaviors": {"alcohol": {"present": true, "amount": 4, "unit": "drinks"}, ...},
    --  "feeling": 2, "notes": "..."}   NULL = not tagged yet (the bot retries).
    tags        jsonb
);
CREATE INDEX journal_entries_date_idx ON journal_entries (entry_date);
-- One check-in row per day; button taps update it.
CREATE UNIQUE INDEX journal_checkin_per_day ON journal_entries (entry_date) WHERE source = 'checkin';

-- Behaviours asked every morning with yes/no buttons. Change with /track in Telegram.
CREATE TABLE journal_tracked (
    behavior  text PRIMARY KEY,
    position  serial
);
INSERT INTO journal_tracked (behavior) VALUES
    ('alcohol'), ('late_meal'), ('late_caffeine'), ('work_stress'),
    ('anxiety'), ('low_mood'), ('sexual_activity'), ('pet_in_bed');

-- One row per day and behaviour, for dashboards and the Phase 4 pattern report.
-- When a day has several entries for one behaviour, one that carries an amount wins
-- ("4 beers" over a yes tap); otherwise the latest.
CREATE VIEW journal_behaviors AS
SELECT DISTINCT ON (e.entry_date, b.key)
       e.entry_date,
       b.key                              AS behavior,
       (b.value->>'present')::boolean     AS present,
       (b.value->>'amount')::numeric      AS amount,
       b.value->>'unit'                   AS unit,
       e.source
FROM journal_entries e, jsonb_each(e.tags->'behaviors') b
ORDER BY e.entry_date, b.key, (b.value->>'amount') IS NULL, e.ts DESC;
