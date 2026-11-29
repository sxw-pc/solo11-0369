CREATE TABLE IF NOT EXISTS portfolios (
    portfolio TEXT PRIMARY KEY,
    catalog_owner TEXT NOT NULL,
    purchaser TEXT NOT NULL,
    exchange_approver TEXT NOT NULL,
    meter_owner TEXT NOT NULL,
    policy_owner TEXT NOT NULL,
    allocator TEXT NOT NULL,
    next_slot INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sku_shapes (
    portfolio TEXT NOT NULL REFERENCES portfolios,
    family TEXT NOT NULL,
    size TEXT NOT NULL,
    factor INTEGER NOT NULL CHECK (factor > 0),
    PRIMARY KEY (portfolio, family, size)
);
CREATE TABLE IF NOT EXISTS catalog_offers (
    portfolio TEXT NOT NULL REFERENCES portfolios,
    offer TEXT NOT NULL,
    family TEXT NOT NULL,
    size TEXT NOT NULL,
    region TEXT NOT NULL,
    matching TEXT NOT NULL CHECK (matching IN ('exact','normalized')),
    max_term INTEGER NOT NULL,
    PRIMARY KEY (portfolio, offer),
    FOREIGN KEY (portfolio, family, size) REFERENCES sku_shapes
);
CREATE TABLE IF NOT EXISTS purchases (
    portfolio TEXT NOT NULL REFERENCES portfolios,
    purchase TEXT NOT NULL,
    offer TEXT NOT NULL,
    count INTEGER NOT NULL,
    start_slot INTEGER NOT NULL,
    end_slot INTEGER NOT NULL CHECK (end_slot > start_slot),
    scope TEXT,
    order_reference TEXT NOT NULL,
    PRIMARY KEY (portfolio, purchase),
    UNIQUE (portfolio, order_reference),
    FOREIGN KEY (portfolio, offer) REFERENCES catalog_offers
);
CREATE TABLE IF NOT EXISTS lots (
    portfolio TEXT NOT NULL REFERENCES portfolios,
    lot TEXT NOT NULL,
    purchase TEXT NOT NULL,
    offer TEXT NOT NULL,
    scope TEXT,
    units INTEGER NOT NULL CHECK (units > 0),
    starts INTEGER NOT NULL,
    expires INTEGER NOT NULL CHECK (expires > starts),
    parent TEXT,
    PRIMARY KEY (portfolio, lot),
    FOREIGN KEY (portfolio, purchase) REFERENCES purchases,
    FOREIGN KEY (portfolio, offer) REFERENCES catalog_offers,
    FOREIGN KEY (portfolio, parent) REFERENCES lots
);
CREATE TABLE IF NOT EXISTS exchange_corridors (
    portfolio TEXT NOT NULL REFERENCES portfolios,
    corridor TEXT NOT NULL,
    family TEXT NOT NULL,
    source_region TEXT NOT NULL,
    target_region TEXT NOT NULL,
    starts INTEGER NOT NULL,
    expires INTEGER NOT NULL CHECK (expires > starts),
    limit_units INTEGER NOT NULL CHECK (limit_units > 0),
    PRIMARY KEY (portfolio, corridor)
);
CREATE TABLE IF NOT EXISTS exchange_requests (
    portfolio TEXT NOT NULL REFERENCES portfolios,
    exchange TEXT NOT NULL,
    source TEXT NOT NULL,
    target_offer TEXT NOT NULL,
    source_count INTEGER NOT NULL,
    target_count INTEGER NOT NULL,
    units INTEGER NOT NULL,
    effective INTEGER NOT NULL,
    corridor TEXT,
    evidence TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('pending','approved','cancelled')),
    PRIMARY KEY (portfolio, exchange),
    FOREIGN KEY (portfolio, source) REFERENCES lots,
    FOREIGN KEY (portfolio, target_offer) REFERENCES catalog_offers,
    FOREIGN KEY (portfolio, corridor) REFERENCES exchange_corridors
);
CREATE TABLE IF NOT EXISTS exchange_transfers (
    portfolio TEXT NOT NULL,
    exchange TEXT NOT NULL,
    source TEXT NOT NULL,
    child TEXT NOT NULL,
    units INTEGER NOT NULL,
    effective INTEGER NOT NULL,
    authorization TEXT NOT NULL,
    PRIMARY KEY (portfolio, exchange),
    FOREIGN KEY (portfolio, exchange) REFERENCES exchange_requests,
    FOREIGN KEY (portfolio, source) REFERENCES lots,
    FOREIGN KEY (portfolio, child) REFERENCES lots
);
CREATE INDEX IF NOT EXISTS transfer_source ON exchange_transfers(portfolio,source,effective);
CREATE TABLE IF NOT EXISTS usage_meters (
    portfolio TEXT NOT NULL REFERENCES portfolios,
    tenant TEXT NOT NULL,
    reporter TEXT NOT NULL,
    PRIMARY KEY (portfolio, tenant),
    UNIQUE (portfolio, reporter)
);
CREATE TABLE IF NOT EXISTS usage_revisions (
    portfolio TEXT NOT NULL,
    usage TEXT NOT NULL,
    revision INTEGER NOT NULL,
    slot INTEGER NOT NULL,
    tenant TEXT NOT NULL,
    offer TEXT NOT NULL,
    count INTEGER NOT NULL CHECK (count >= 0),
    evidence TEXT NOT NULL,
    PRIMARY KEY (portfolio, usage, revision),
    FOREIGN KEY (portfolio, tenant) REFERENCES usage_meters,
    FOREIGN KEY (portfolio, offer) REFERENCES catalog_offers
);
CREATE TABLE IF NOT EXISTS usage_heads (
    portfolio TEXT NOT NULL,
    usage TEXT NOT NULL,
    revision INTEGER NOT NULL,
    slot INTEGER NOT NULL,
    PRIMARY KEY (portfolio, usage),
    FOREIGN KEY (portfolio, usage, revision) REFERENCES usage_revisions
);
CREATE INDEX IF NOT EXISTS usage_slot ON usage_heads(portfolio,slot,usage);
CREATE TABLE IF NOT EXISTS allocation_policies (
    portfolio TEXT NOT NULL REFERENCES portfolios,
    revision INTEGER NOT NULL,
    effective INTEGER NOT NULL,
    mode TEXT NOT NULL CHECK (mode IN ('ranked','protected')),
    priorities TEXT NOT NULL,
    floors TEXT NOT NULL,
    evidence TEXT NOT NULL,
    PRIMARY KEY (portfolio, revision)
);
CREATE TABLE IF NOT EXISTS allocation_runs (
    portfolio TEXT NOT NULL REFERENCES portfolios,
    slot INTEGER NOT NULL,
    policy INTEGER NOT NULL,
    fingerprint TEXT NOT NULL,
    covered INTEGER NOT NULL,
    uncovered INTEGER NOT NULL,
    available INTEGER NOT NULL,
    PRIMARY KEY (portfolio, slot),
    FOREIGN KEY (portfolio, policy) REFERENCES allocation_policies
);
CREATE TABLE IF NOT EXISTS coverage (
    portfolio TEXT NOT NULL,
    slot INTEGER NOT NULL,
    usage TEXT NOT NULL,
    usage_revision INTEGER NOT NULL,
    demanded INTEGER NOT NULL,
    covered INTEGER NOT NULL,
    reason TEXT NOT NULL,
    committed INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (portfolio, slot, usage),
    FOREIGN KEY (portfolio, slot) REFERENCES allocation_runs,
    FOREIGN KEY (portfolio, usage, usage_revision) REFERENCES usage_revisions
);
CREATE TABLE IF NOT EXISTS allocations (
    portfolio TEXT NOT NULL,
    slot INTEGER NOT NULL,
    usage TEXT NOT NULL,
    lot TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units > 0),
    PRIMARY KEY (portfolio, slot, usage, lot),
    FOREIGN KEY (portfolio, slot, usage) REFERENCES coverage,
    FOREIGN KEY (portfolio, lot) REFERENCES lots
);
CREATE TABLE IF NOT EXISTS lot_retirements (
    portfolio TEXT NOT NULL,
    lot TEXT NOT NULL,
    last_slot INTEGER NOT NULL,
    remaining_capacity INTEGER NOT NULL,
    used_on_last_slot INTEGER NOT NULL,
    PRIMARY KEY (portfolio, lot),
    FOREIGN KEY (portfolio, lot) REFERENCES lots,
    FOREIGN KEY (portfolio, last_slot) REFERENCES allocation_runs(portfolio, slot)
);

CREATE TABLE IF NOT EXISTS exchange_batches (
    portfolio TEXT NOT NULL REFERENCES portfolios,
    batch TEXT NOT NULL,
    authorization TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units > 0),
    PRIMARY KEY (portfolio, batch)
);
CREATE TABLE IF NOT EXISTS exchange_batch_members (
    portfolio TEXT NOT NULL,
    batch TEXT NOT NULL,
    ordinal INTEGER NOT NULL,
    exchange TEXT NOT NULL,
    PRIMARY KEY (portfolio, batch, ordinal),
    UNIQUE (portfolio, exchange),
    FOREIGN KEY (portfolio, batch) REFERENCES exchange_batches,
    FOREIGN KEY (portfolio, exchange) REFERENCES exchange_transfers
);

CREATE TABLE IF NOT EXISTS coverage_commitments (
    portfolio TEXT NOT NULL REFERENCES portfolios,
    commitment TEXT NOT NULL,
    tenant TEXT NOT NULL,
    offer TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units > 0),
    start_slot INTEGER NOT NULL,
    end_slot INTEGER NOT NULL CHECK (end_slot > start_slot),
    guarantee TEXT NOT NULL CHECK (guarantee IN ('fixed','substitutable')),
    sources TEXT NOT NULL,
    order_reference TEXT NOT NULL,
    authorization TEXT NOT NULL,
    evidence TEXT NOT NULL,
    PRIMARY KEY (portfolio, commitment),
    UNIQUE (portfolio, order_reference),
    UNIQUE (portfolio, authorization),
    FOREIGN KEY (portfolio, tenant) REFERENCES usage_meters,
    FOREIGN KEY (portfolio, offer) REFERENCES catalog_offers
);

CREATE TABLE IF NOT EXISTS commitment_settlements (
    portfolio TEXT NOT NULL,
    slot INTEGER NOT NULL,
    commitment TEXT NOT NULL,
    tenant TEXT NOT NULL,
    promised INTEGER NOT NULL,
    covered INTEGER NOT NULL,
    released INTEGER NOT NULL,
    allocations TEXT NOT NULL,
    PRIMARY KEY (portfolio, slot, commitment),
    FOREIGN KEY (portfolio, slot) REFERENCES allocation_runs,
    FOREIGN KEY (portfolio, commitment) REFERENCES coverage_commitments
);
