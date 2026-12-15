-- Сирі події (ADR-0002). Ідемпотентність — первинні ключі (припущення A1).

CREATE TABLE IF NOT EXISTS races (
    race_id     text PRIMARY KEY,
    payload     jsonb NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS timer_events (
    timer_id    text   NOT NULL,
    seq         bigint NOT NULL,
    type        text   NOT NULL,
    race_id     text,              -- лише arrival
    payload     jsonb  NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (timer_id, seq)
);
CREATE INDEX IF NOT EXISTS timer_events_race_idx ON timer_events (race_id) WHERE race_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS ring_replacements (
    old_ring    text NOT NULL,
    new_ring    text NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (old_ring, new_ring)
);

-- Дублікати з тим самим ключем, але іншим тілом (A2): перша подія виграє, решта — сюди.
CREATE TABLE IF NOT EXISTS event_conflicts (
    id          bigserial PRIMARY KEY,
    event_key   text  NOT NULL,
    existing    jsonb NOT NULL,
    incoming    jsonb NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now()
);
