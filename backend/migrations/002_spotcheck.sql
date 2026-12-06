-- Blind three-axis colour-judgement spot-check orders (盲判抽检单).
-- The class shares one quota pool (额度) and one family-wise 5% alarm level.

CREATE TABLE spotcheck_quota (
    id smallint PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    -- The opening guard only accepts orders when balance covers cost; a
    -- retroactive late-unseal clawback can technically drive this negative if
    -- the refunded units were already re-spent, so no non-negative CHECK here.
    balance integer NOT NULL,
    total integer NOT NULL CHECK (total >= 0),
    updated_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO spotcheck_quota (id, balance, total) VALUES (1, 100, 100)
    ON CONFLICT (id) DO NOTHING;

CREATE TABLE spotcheck_quota_ledger (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id uuid,
    movement text NOT NULL CHECK (movement IN ('charge','refund','clawback','adjustment','topup')),
    amount integer NOT NULL,
    balance_after integer NOT NULL,
    actor_id uuid REFERENCES users(id),
    note text,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX spotcheck_ledger_order ON spotcheck_quota_ledger (order_id, id);

-- A sealed 判色包: one photo's approved three-axis colour-difference verdict.
CREATE TABLE judgment_packs (
    id uuid PRIMARY KEY,
    code text NOT NULL UNIQUE,
    motif text NOT NULL,
    photo_id text,
    source_run_id uuid REFERENCES runs(id),
    axes jsonb NOT NULL DEFAULT '{}'::jsonb,
    verdict jsonb NOT NULL DEFAULT '{}'::jsonb,
    status text NOT NULL DEFAULT 'pool'
        CHECK (status IN ('pool','issued','opened','returned')),
    order_id uuid,
    draw_position integer,
    created_by uuid REFERENCES users(id),
    opened_at timestamptz,
    returned_at timestamptz,
    returned_sealed boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX judgment_packs_motif_pool ON judgment_packs (motif, created_at, id)
    WHERE order_id IS NULL;
CREATE INDEX judgment_packs_order ON judgment_packs (order_id);

CREATE TABLE spot_check_orders (
    id uuid PRIMARY KEY,
    code text NOT NULL UNIQUE,
    motif text NOT NULL,
    run_id uuid REFERENCES runs(id),
    population_size integer NOT NULL CHECK (population_size >= 1),
    draw_count integer NOT NULL CHECK (draw_count >= 1),
    error_threshold integer NOT NULL CHECK (error_threshold >= 1),
    max_error_rate numeric(6,4) NOT NULL DEFAULT 0.1000 CHECK (max_error_rate BETWEEN 0 AND 1),
    family_alpha numeric(6,4) NOT NULL DEFAULT 0.0500 CHECK (family_alpha BETWEEN 0 AND 1),
    risk jsonb NOT NULL,
    rng_seed bigint,
    rng_order jsonb NOT NULL,
    quota_cost integer NOT NULL DEFAULT 1 CHECK (quota_cost >= 1),
    quota_balance_after integer,
    status text NOT NULL DEFAULT 'created'
        CHECK (status IN ('created','inspecting','alarmed','completed','cancelled')),
    refund_status text NOT NULL DEFAULT 'none'
        CHECK (refund_status IN ('none','pending','refunded','denied','reversed')),
    refund_amount integer NOT NULL DEFAULT 0 CHECK (refund_amount >= 0),
    clawed_back_amount integer NOT NULL DEFAULT 0 CHECK (clawed_back_amount >= 0),
    alarm jsonb,
    note text,
    created_by uuid NOT NULL REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    cancelled_at timestamptz,
    CHECK (error_threshold <= draw_count),
    CHECK (draw_count <= population_size)
);

-- The original order's canonical random draw list and per-position verdict.
CREATE TABLE spot_check_packs (
    order_id uuid NOT NULL REFERENCES spot_check_orders(id) ON DELETE CASCADE,
    pack_id uuid NOT NULL REFERENCES judgment_packs(id),
    position integer NOT NULL CHECK (position >= 1),
    wrong boolean,
    verdict_at timestamptz,
    UNIQUE (order_id, position),
    UNIQUE (order_id, pack_id)
);
CREATE INDEX spot_check_packs_pack ON spot_check_packs (pack_id);

-- Append-only arrival log for unseal / verdict / return records.  Late records
-- are still attributed to the original order and adjudicated by its plan.
CREATE TABLE spot_check_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id uuid NOT NULL REFERENCES spot_check_orders(id),
    pack_id uuid NOT NULL REFERENCES judgment_packs(id),
    kind text NOT NULL CHECK (kind IN ('unseal','verdict','return')),
    wrong boolean,
    sealed boolean,
    occurred_at timestamptz NOT NULL DEFAULT now(),
    payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    actor_id uuid REFERENCES users(id),
    received_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX spot_check_events_order ON spot_check_events (order_id, id);
CREATE INDEX spot_check_events_pack ON spot_check_events (pack_id, id);

ALTER TABLE judgment_packs
    ADD CONSTRAINT judgment_packs_order_fk
    FOREIGN KEY (order_id) REFERENCES spot_check_orders(id);
