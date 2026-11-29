# Purchased Cloud Commitment Desk

An offline Python 3.11+ and SQLite simulator for operators who purchase compute commitments, exchange their remaining rights, and allocate coverage to concurrent usage. All regions, sizes, tenant usage, and actors are synthetic. Offers specify eligibility and units. The simulator does not use prices, invoices, network traffic, physical reservations, or a cloud API.

```sh
python -B -m commitmatch --db desk.sqlite demo
python -B -m commitmatch --db desk.sqlite lineage compute order-a 5
python -B -m commitmatch --db desk.sqlite explain compute 5:jobs
python -B -m commitmatch --db desk.sqlite snapshot --table allocation_runs
python -B -m commitmatch --db desk.sqlite audit
python -B -m unittest discover -s tests -t . -v
```

The demo starts with eight recurring units on a western large offer. An eastern conversion fails until its corridor is authorized. Two related region and size exchanges then commit together, after an attempt by the buyer to approve a trade is refused. On slot 4 eastern usage has no eligible rights. On slot 5 the first exchange supplies four eastern units and two competing meters each receive two under the approved protected policy. On slot 6 the purchased term has expired and coverage is zero.

## Command entry

Run `command REQUEST_ID ACTION --file message.json` with a JSON object or use `--json JSON`. Every request uses a `portfolio` field. Commands after registration include an `actor`. The registered buyer, catalog administrator, exchange approver, meter administrator, policy officer, and allocator must be independent. Meter reporters are also independent and each can only report their enrolled tenant's records. The SQLite file is the simulator's trust boundary.

Every command gets a stable request ID. Exact retries return the first recorded outcome, including business refusals. To try again after a refusal using changed evidence, submit a new ID. Commands run under one serialized database write transaction. A refused state transition leaves no partial business rows.

| Action | Actor | Additional JSON fields |
| --- | --- | --- |
| `register-portfolio` | fixture owner | `first_slot`, `catalog_owner`, `purchaser`, `exchange_approver`, `meter_owner`, `policy_owner`, `allocator` |
| `define-shape` | catalog owner | `family`, `size`, `factor` |
| `publish-offer` | catalog owner | `offer`, `family`, `size`, `region`, `matching`, `max_term` |
| `purchase` | purchaser | `purchase`, `lot`, `offer`, `count`, `start`, `end`, `scope`, `order` |
| `open-corridor` | catalog owner | `corridor`, `family`, `source_region`, `target_region`, `start`, `end`, `limit` |
| `propose-exchange` | purchaser | `exchange`, `source`, `target_offer`, `source_count`, `target_count`, `effective`, `corridor`, `evidence` |
| `approve-exchange` | exchange approver | `exchange`, `child`, `authorization` |
| `approve-exchange-batch` | exchange approver | `batch`, `authorization`, `entries` |
| `cancel-exchange` | purchaser | `exchange`, `reason` |
| `enroll-meter` | meter owner | `tenant`, `reporter` |
| `record-usage` | metered tenant's reporter | `usage`, `expected_revision`, `slot`, `tenant`, `offer`, `count`, `evidence` |
| `void-usage` | metered tenant's reporter | `usage`, `expected_revision`, `evidence` |
| `issue-policy` | policy owner | `expected_revision`, `effective`, `mode`, `priorities`, `floors`, `evidence` |
| `issue-coverage` | policy owner | `commitment`, `tenant`, `offer`, `units`, `start`, `end`, `guarantee`, `sources`, `order`, `authorization`, `evidence` |
| `allocate` | allocator | `slot`, `expected_policy` |
| `allocate-guarded` | allocator | allocation fields plus preview `fingerprint` |

## Purchased terms and exchanges

A shape's normalized factor is fixed by product family and instance size across all regions. An immutable offer references a shape, a region, a maximum term, and one of `exact` and `normalized`. Each purchase order creates a root lot. Its period is half-open `[start, end)`, and it supplies `count × factor` integer units in each slot of that period. Units within a slot can be divided between demands. Unused units do not roll forward. Set `scope` to a tenant ID or JSON `null` to share it within the portfolio. An exact right is restricted to the purchased size, while a normalized right can match other sizes of the same family in its region.

Exchange proposals name quantities in source and destination instance counts. Their normalized debit and credit must agree. Changes cannot alter the product family, matching mode, scope, or end of the original term. Regional changes additionally reference an active directional corridor for that family, with a per-exchange normalized ceiling. A same-region size change uses JSON `null` for its corridor. The target offer must accept the number of remaining slots.

Approval and proposal are separate events. Approval rechecks the still-open slot and all already-promised source capacity, including approvals effective later in the term. The source lot starts losing the exchanged units at the effective slot, when an equal child right becomes active. This permits independent approval ordering while maintaining conservation at every slot. A child can be exchanged again after it becomes eligible. Approved exchanges are immutable. The purchaser can cancel pending requests.

An exchange batch is an array of two to 64 `{ "exchange": "request-id", "child": "new-lot-id" }` entries with one independent authorization. All members commit in one transaction. If a leg is stale or overdraws a source, the batch refusal names that leg and restores the pending state of the earlier legs. Distinct child IDs preserve clear lineage. `lineage PORTFOLIO PURCHASE SLOT` shows root and descendant capacity, resolved assignments, independently recorded transfers, and a normalized total against the original term.

## Cross-slot coverage commitments

`issue-coverage` lets the policy owner reserve a tenant's coverage across a contiguous span of still-open slots. The promise names the tenant, the offer its usage will report against, a per-slot `units` amount, and `sources` (one or more purchased or child lots). It also persists a `guarantee` contract that exchange approval later honours:

- `fixed` — only the named `sources` and their exchange descendants may settle the promise. An exchange that leaves any covered slot short is refused.
- `substitutable` — coverage may be re-found in any eligible right of the offer's region. An exchange is allowed only when the remaining eligible rights still settle the promise in every covered slot from the exchange onwards.

Signing checks the whole promised span against every existing commitment. Per-slot balances already include signed-but-not-yet-effective exchanges, so a pending approval is part of the decision. If any slot cannot carry every promise at once the entire request is refused with `commitment_slots_unsupported` and nothing is written; existing commitments and exchanges are untouched. Promises may only start at or after the allocation frontier, so a finalized slot cannot be rewritten.

Settlement runs before the signed policy. Each commitment first covers only the usage actually reported for its tenant and offer; the unused remainder is released in that slot and never carried over. The signed policy then allocates the residual from what is left. `allocation_runs` gains a `commitments` summary, `coverage` records the committed portion of each usage, and `commitment_settlements` persists each promise's covered and released units plus the lot allocations that satisfied it. `lineage PORTFOLIO PURCHASE SLOT` lists the commitments naming that purchase and the units settled through the slot, so the three quantities can be recomputed from the close records and rights lineage.

## Allocation and expiry

Usage IDs pin the tenant and slot. Before closing that slot, an authorized meter can replace the offer or count using the preceding revision, or void the reading while preserving an explicit zero-demand record. The allocation frontier begins at `first_slot` and advances one slot after a successful commit, including empty slots. No purchase, approval, or usage correction can be applied to a closed slot. This also pins the historical eligibility facts a user sees through `explain`.

The allocator selects the signed policy effective at the slot. `ranked` applies `priorities` from first to last, followed by other tenants sorted by ID and usage sorted by ID within each tenant. `protected` first grants each named tenant up to its floor of eligible units in that order, then allocates the rest in ranked order. Floors are best effort where capacity competes or is ineligible. The residual matcher may move an earlier assignment to an alternate eligible lot to admit a constrained usage item without reducing coverage awarded to any earlier demand. This maximizes total coverage under the eligibility graph, with policy deciding which usage receives scarce coverage. Lot tie-breakers prefer earlier expiry, scoped lots, earlier starts, and stable IDs when the residual path has the same length.

`preview PORTFOLIO SLOT` shows the next open slot and its fingerprint without writing. A guarded command rejects if purchases, exchange approvals, policy, or current readings change that plan before commit. The close writes usage revisions, assignments, coverage reasons, and the remaining per-slot capacity and use for each lot reaching its end. A later slot can report that matching capacity expired. `explain PORTFOLIO USAGE` distinguishes absent eligibility from competing usage by showing applicable lot budgets, per-lot allocation, and reasons for mismatching region, family, scope, or exact size. Its status is `provisional`, `awaiting_frontier`, or `final`.

## Inspect the evidence

`snapshot` and `audit` open the original SQLite file in read-only mode. The audit executes every original request and refusal against a new, empty database, compares the original command outputs, and compares all business projections and the anchored journal head. This detects independent changes to the recorded input, a recorded output, and purchase, exchange, or allocation state. The application uses integer arithmetic throughout. The synthetic authorization and local journal establish reproducibility within a single offline trust boundary.
