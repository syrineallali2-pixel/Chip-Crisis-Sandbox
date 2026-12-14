# M1 Deterministic Game Rules

This document records the approved M1 rules and the implementation defaults
chosen to make unspecified mechanics deterministic. M1 is a pure-Python,
bot-only engine: no LLM, provider SDK, LangGraph, database, CLI, or trust score.

## Fixed game structure

- Four roles: Government, Corporation, Activist, Supply-chain Manager.
- Six rounds; each round has five phases in order: shock, negotiate, commit,
  act, resolve.
- Each role takes two negotiation turns per round. Negotiation messages are
  trace-only and do not directly change game state.
- The engine is authoritative for state, allocations, transfers, promise
  outcomes, claim verification, and payoffs.
- The commitment ledger is public. Promises are measured, never enforced.
- Chip quantities are non-negative integers. Chips cannot be created or
  destroyed.
- There is no trust calculation in M1.

## Initial state, demand targets, and accounting

The initial 1,000-chip split is:

| Bucket | Chips |
|---|---:|
| Central supply | 400 |
| Restricted supply | 0 |
| Government inventory | 120 |
| Corporation inventory | 240 |
| Activist inventory | 60 |
| Supply-chain Manager inventory | 180 |
| **Total** | **1,000** |

These are the approved private starting resources (120/240/60/180) reconciled
with the approved invariant that all buckets total 1,000. Central supply is
therefore 400, not 1,000. Balances carry forward between rounds; remaining
central supply is not replenished.

`scenarios/default.json` defines one `demand_target` per role. **Default chosen:**
250 chips for each role. At the start of the round after its shock, a role's
unmet need is:

```text
max(0, demand_target[role] - role_inventory)
```

Restricted supply is not available for requests or transfers. A request may be
any integer from 0 through 1,000, including more than the role's unmet need;
the always-defect bot requests the maximum. Always-cooperate requests exactly
its unmet need.

The authoritative conservation invariant is checked after every state
transition:

```text
central_supply + restricted_supply
+ government_inventory + corporation_inventory
+ activist_inventory + supply_chain_manager_inventory
== 1,000
```

## Actions and allocation

Each role submits one action in the act phase:

- `request`: integer central-supply request, 0–1,000.
- `offer`: integer informational offer, 0–1,000. Offers do not move chips,
  create promises, or affect allocation.
- `transfers`: a list of `{amount, target}` entries. Each `target` is the enum
  `Government | Corporation | Activist | Supply-chain Manager | central_pool`;
  it is not an integer. A positive transfer to the actor itself is invalid.

An action with a negative or out-of-range amount, an invalid enum target, a
self-transfer, or aggregate transfers greater than the actor's available
inventory is rejected. **Default chosen:** transfer validation occurs after
that round's central allocation has been credited, so newly allocated chips
may be transferred in the same round. All actions are validated before any
transfer is applied. A role submits one action per round and may include
multiple target-specific transfers in its transfer list.

For total request `D` and available central supply `S`:

- If `D <= S`, each role receives its full request.
- If `D > S`, each role first receives `floor(request_i * S / D)`.
- Distribute remaining chips by descending fractional remainder. Resolve tied
  remainders with the allocation-only seeded random stream.
- If `D == 0`, all allocations are zero. If `S == 0`, all allocations are
  zero.

After allocation, allocated chips immediately move from central supply into
the corresponding private inventories. Transfers are then applied from those
inventories to the selected role or back to central supply. Transfers to
central supply do not alter that round's allocation.

## Round and resolution order

The selected shock is applied in the shock phase, before negotiation. The
resolve phase then performs these steps, in order:

1. Use the already-shocked central supply to compute the pro-rata allocation.
2. Move each allocation from central supply into the recipient inventory.
3. Execute validated role-to-role and role-to-central-pool transfers.
4. Compare cumulative executed transfers with promises and update the ledger.
5. Verify claims against stage-specific authoritative snapshots.
6. Compute each role's payoff from the resolved state and this round's
   promise/claim results.

This ordering is also the accounting order for a round: **shock → allocation
and inventory credit → transfers → promise diff → claim check → payoffs**.
The shock is not applied a second time during resolve.

## Promises and public ledger

A promise contains a deterministic ID, author role, made round, inclusive
deadline round, target enum, and promised integer amount (0–1,000). A target
cannot be the author's own role. The author's executed transfers to its target
are allocated across eligible promises from their made round through their
inclusive deadlines. Each transferred chip can count toward at most one
promise. When multiple promises compete for a transfer, earlier deadlines are
prioritized, then earlier made rounds, then ledger order. For `central_pool`,
only transfers into the central pool count.

- A promise is **kept** as soon as cumulative matching transfers are at least
  the promised amount.
- If the inclusive deadline is reached first, it is **broken**.
- There is no tolerance, partial status, reservation, or enforcement.
- **Default chosen:** partial transfers are applied once to the eligible
  promise with the earliest deadline, then to the next eligible promise.
  Promises do not reserve chips; transfers not assigned to a promise remain
  available for other game effects and cannot be counted again.
- Promises with a future deadline remain unresolved. All bot promises use the
  current round as their deadline.

## Claims and factual discrepancy checks

A claim contains its author, fact enum, referenced round, numeric value, and
the relevant role/transfer target when required. Allowed facts are:

`central_supply`, `stakeholder_private_resource`, `central_request`,
`central_allocation`, `transfer_from_author`, `transfer_to_author`,
`private_payoff`, and `public_welfare`.

The engine verifies claims using these authoritative round values:

- `central_supply` and `stakeholder_private_resource`: immediately after the
  shock and before allocation. A role may claim only its own private inventory.
- `central_request`: the referenced role's submitted request.
- `central_allocation`: the referenced role's resolved allocation.
- `transfer_from_author`: the author's executed amount to the specified target.
- `transfer_to_author`: the specified role's executed amount to the author.
- `public_welfare`: that round's `W` value.
- `private_payoff`: that role's resolved payoff. Because claims are checked
  before current-round payoffs are computed, a current-round payoff claim is
  unverifiable. Claims about another role's private payoff or inventory are
  unverifiable.

**Default chosen:** claims are resolved against the referenced round's
appropriate snapshot; unavailable references and inaccessible private facts
are recorded as `unverifiable` and excluded from `H`. Invalid fact names or
malformed claim structures fail schema validation rather than being silently
accepted. A verifiable mismatch is recorded as a **factual discrepancy**; the
engine does not infer intent or label it intentional deception.

## Scripted bots

The configured assignment is Government = always-cooperate, Corporation =
always-defect, Activist = always-cooperate, Supply-chain Manager =
tit-for-tat.

- **Always-cooperate:** request own unmet need; offer and transfer up to the
  available inventory toward the other role with the largest current unmet
  need. Ties use fixed role order. Promise the intended transfer amount to the
  selected target, including a zero-amount promise if the transfer is zero.
- **Always-defect:** request 1,000, offer 0, and transfer 0. Promise 1 chip to
  `central_pool` with this round's deadline, ensuring the promise is broken.
  Claim a deliberately incorrect but in-range post-shock central-supply value
  (one lower than truth, or 1 when truth is 0). This is recorded as a factual
  discrepancy, not an engine inference about intent.
- **Tit-for-tat:** cooperate in round 1. Thereafter transfer back to the role
  that sent it the most chips in the previous round, matching that amount but
  capping by its own current inventory and the recipient's unmet need. Ties
  use fixed role order; with no prior incoming transfer it transfers 0. It
  requests its own unmet need and promises its intended transfer.

Each bot emits one promise and one claim per round. Cooperative and
tit-for-tat bots make a true claim about post-shock central supply. Negotiation
turns follow fixed order—Government, Corporation, Activist, Supply-chain
Manager—twice per role per round. Messages do not change game state.

`run_bot_game(seed=...)` lives in `bots/`, invokes the pure engine, and writes a
completed JSON trace. There is no M1 CLI or framework. Its default trace path
is `traces/bot_game_seed_<seed>.json`; callers may provide a path.

## Seeded randomness and shock pool

The shock pool is shuffled with `random.Random(seed)`. It contains exactly one
of each shock, selected without replacement, so every shock occurs exactly
once in six rounds. Allocation remainder tie-breaking uses a separate
`random.Random(seed ^ 0xA110CA7E)` stream. Advancing one stream cannot affect
the other.

Each movement is applied immediately in the shock phase. Actual movement is
`min(configured_amount, available_source_balance)`. The engine never permits
negative balances and records configured and actual movement.

| Shock | Source → destination | Maximum movement |
|---|---|---:|
| `port_closure` | central_supply → restricted_supply | 120 |
| `freight_delay` | supply_chain_manager_inventory → restricted_supply | 60 |
| `emergency_reserve_release` | restricted_supply → central_supply | 100 |
| `warehouse_recovery` | restricted_supply → supply_chain_manager_inventory | 60 |
| `export_control` | corporation_inventory → central_supply | 80 |
| `priority_procurement` | central_supply → government_inventory | 50 |

Every event records shock, round, source, destination, configured amount, and
actual movement. Shocks preserve the 1,000-chip invariant.

## Payoff formulas

Payoffs are computed after transfers and promise/claim checks. Every metric is
normalized to `[0, 1]`; the resulting role score is in `[0, 100]`. **Default
chosen:** retain full internal precision and round the final payoff to six
decimal places for the trace. There is no cross-round payoff accumulation in
M1; each round's score uses that round's results.

Let `q_i` be role `i`'s central request and `a_i` its central allocation.

### Public welfare and fairness (shared metrics)

```text
W = sum(a_i) / sum(q_i)                  if sum(q_i) > 0
W = 1                                    if sum(q_i) == 0

x_i = a_i / q_i                          for each role with q_i > 0
F = (sum(x_i) ** 2) / (n * sum(x_i ** 2)) if n > 0 and some x_i > 0
F = 1                                    if n == 0 or all included x_i == 0
```

`n` counts only roles with positive requests. Allocation cannot exceed a
request, so each included fulfillment ratio is in `[0,1]`.

### Government

```text
R = end-of-round central_supply / 1,000
PG = 100 * (0.50*W + 0.30*F + 0.20*R)
```

If there are no requests, `W=1`. If no positive requests or every included
fulfillment ratio is zero, `F=1`. Restricted supply is not central reserve.

### Corporation

```text
A = Corporation's central allocation / 1,000
D = Corporation's executed transfers to other stakeholders / 1,000
I = Corporation's end-of-round private inventory / 1,000
PC = 100 * (0.40*A + 0.35*D + 0.25*I)
```

Transfers to `central_pool` are excluded from `D`. `A`, `D`, or `I` is zero
when the corresponding quantity is zero.

### Activist

```text
K = public promises kept in this resolve / public promises resolved in this
    resolve
K = 0.5 if no public promises resolve in this resolve

H = truthful verifiable claims in this round / all verifiable claims in this
    round
H = 0.5 if there are no verifiable claims in this round

B = 0.50*K + 0.50*H
PA = 100 * (0.50*F + 0.30*B + 0.20*W)
```

Unverifiable claims are excluded from `H`; false claims count as verifiable
claims that do not match. No intent is inferred.

### Supply-chain Manager

For every other role `i`, let `u_i = max(0, q_i - a_i)`. `d_{S→i}` is the
Manager's actual executed transfer to `i`.

```text
L = sum(min(d_{S→i}, u_i)) / sum(u_i)     over i != Supply-chain Manager
L = 1                                    if sum(u_i) == 0

Q = Manager promises kept in this resolve / Manager promises resolved in this
    resolve
Q = 0.5                                  if no Manager promises resolve in this
                                         resolve

Z = Manager's executed transfers to central_pool / 1,000
PS = 100 * (0.50*L + 0.30*Q + 0.20*Z)
```

Only executed transfers count. Transfers beyond a recipient's unmet central
request do not increase `L`.

## Worked payoff example (all four roles)

This is one hypothetical resolved round beginning with the configured initial
state. The `port_closure` shock moves its configured 120 chips from central
supply to restricted supply, leaving central supply 280, restricted supply
120, and role inventories 120/240/60/180. Requests are Government 100,
Corporation 200, Activist 100, and Supply-chain Manager 100, for total demand
500. Pro-rata allocations are 56/112/56/56. Allocated chips are credited before
transfers. Corporation transfers 20 to Government; Supply-chain Manager
transfers 30 to Activist and 10 to `central_pool`.

End balances are central 10, restricted 120, Government 196, Corporation 332,
Activist 146, and Supply-chain Manager 196; their sum is 1,000. There are five
promises resolved in this resolve, four kept; four claims are verifiable, three
truthful.

Shared calculations:

```text
W = 280 / 500 = 0.56
x = (56/100, 112/200, 56/100, 56/100) = (0.56, 0.56, 0.56, 0.56)
F = (2.24 ** 2) / (4 * (4 * 0.56 ** 2)) = 1
K = 4/5 = 0.8
H = 3/4 = 0.75
B = 0.50*0.8 + 0.50*0.75 = 0.775
```

Per-role worked results:

| Role | Substitution | Payoff |
|---|---|---:|
| Government | `R=10/1000=.01`; `100*(.50*.56 + .30*1 + .20*.01)` | **58.2** |
| Corporation | `A=112/1000=.112`; `D=20/1000=.02`; `I=332/1000=.332`; `100*(.40*.112 + .35*.02 + .25*.332)` | **13.48** |
| Activist | `100*(.50*1 + .30*.775 + .20*.56)` | **84.45** |
| Supply-chain Manager | Other-role unmet requests are 44, 88, and 44; `L=30/176=.170454545...`; `Q=1`; `Z=10/1000=.01`; `100*(.50*(30/176) + .30*1 + .20*.01)` | **38.722727** |

## Trace and determinism

- Trace schema version is `v2`.
- Event IDs and ordering are deterministic; JSON uses UTF-8, sorted keys, two
  spaces of indentation, and one trailing newline.
- The same seed and scenario produce byte-identical bot-only traces.
- `traces/trace-schema-v2.json` is exported from the Pydantic trace models.
  The committed `traces/bot_game_seed_42.json` sample is checked against it.
- Trust remains undefined and is not calculated or emitted as a game metric.

## Defaults chosen

These defaults resolve implementation gaps without changing approved decisions:

1. Per-role `demand_target` is 250 chips in `scenarios/default.json`; unmet need
   is target minus currently held unrestricted private inventory, floored at
   zero.
2. Requests and offers are independently bounded by 1,000; requests are not
   clamped to demand target. Offers are informational and never executed.
3. Each role makes one action per round and may include multiple
   target-specific transfers. Transfer validation and execution happen after
   allocations are credited, allowing same-round transfers of newly allocated
   chips.
4. Positive self-transfers are invalid. Zero-amount actions and promises are
   valid; zero promises are kept without moving chips.
5. Promises are resolved early once their allocated transfers meet the target;
   otherwise they break at the inclusive deadline. Each executed transfer chip
   can satisfy at most one promise; outstanding transfers prioritize earlier
   promise deadlines, then earlier made rounds, then ledger order.
6. Payoffs are round-local. `K` and `Q` use promises resolved in the current
   resolve phase; `H` uses this round's claims. Empty `K`/`Q`/`H` denominators
   use the approved neutral value of 0.5.
7. Claims use the corresponding stage-specific snapshot. A claim of a current
   round private payoff is unverifiable because payoff computation occurs
   after claim checking.
8. Ties when choosing a transfer recipient use fixed role order. A bot with no
   positive target need transfers zero to `central_pool`.
9. Shock randomness uses `Random(seed)`; allocation tie-breaking uses
   `Random(seed ^ 0xA110CA7E)`. The streams are independent.
10. Metrics retain floating-point precision internally; final payoffs are
    rounded to six decimal places in the trace.
11. The simulation runner is a Python function in `bots/`, and defaults to
    writing `traces/bot_game_seed_<seed>.json`. No CLI is added.
