# Project Atreides — AI-assisted multi-asset settlement governance, with custodial routing

> **Claim label: research.**
> This repository is research code. It is not audited, not production-qualified, and
> has never been used to move real money. Every surface that could reach a payment
> rail refuses to by construction. The four labels this programme uses are *research*,
> *experimental*, *validated* and *production-qualified*; all five repositories are at
> the first, and this label changes only when evidence changes it.

**Last updated:** 18 Nov 2026. Release `v1.0.1` (minimum viable product closed, orders MVP-0 to MVP-5C).

> **What CFMA is (18 November 2026).** CFMA (Cannae Financial Markets Architecture) is a
> synthetic simulator of a self-clearing US broker-dealer with agentic AI built in, across five
> public repositories. One synthetic retail customer runs from account opening to account statement
> through real components: onboarding and identity checks, a recommended order through market access
> controls, a venue fill, Continuous Net Settlement, the firm's double-entry books, a trade
> confirmation and a statement. The daily close computes customer reserve, net capital and
> possession or control from those books, checks them against an independent oracle, reconciles the
> stock record against an independent street side, and drafts Rule 17a-11 notices for a human
> Financial and Operations Principal. Agents advise; a verified human approves every consequential
> decision. It is research code on synthetic data: not production, not a compliance claim, and
> connected to no real venue, depository or bank. Release `v1.0.1`. Live view: the public Common
> Operating Picture, https://cannae-cop-public-production.up.railway.app/section/controls
>
> In that simulator, **Atreides is the post-trade layer**: account lifecycle, settlement, the firm's
> books, customer protection and capital computations, reconciliation, client reporting, and the
> golden path run.

> The description below predates 18 November 2026 and is kept as design history; the current
> identity is stated above.

Atreides is a **governance layer for multi-asset settlement**. It sits above the
systems that actually move securities and money, governs the decision behind each
operation, selects the settlement path from an approved registry, and records the
whole thing as one replayable decision-of-record.

**Multi-asset** is a scope claim the code carries, not a slogan. Six securities
rails (`FICC_GSD_DVP`, `FICC_GCF_REPO`, `FICC_SPONSORED_DVP`, `FEDWIRE_SECURITIES`,
`FEDWIRE_FUNDS`, `SWIFT_MT202`), nine cash rails (Fedwire, CHIPS, FedNow,
NSS/DTC-NSCC, FICC GSD funds-only, correspondent, tokenized deposit, regulated
stablecoin, and a permanently reserved wholesale-tokenized placeholder), and three
settlement kinds (DvP, mark-to-market margin call, end-of-day net funding). Every
cash rail carries an explicit **finality class** — `GROSS_FINAL`, `DEFERRED_NET`,
`LEDGER_FINAL`, or `CORRESPONDENT_DEPENDENT` — because a rail choice that does not
state when the money becomes irrevocable has not actually been made.

A fifth class, `DETERMINATION_DEPENDENT`, belongs to the **obligation** rather than
to any rail, and no rail maps to it. It exists for contingent-payout instruments —
event contracts are the clearest case — where the cash leg is irrevocable on its
rail's own terms while the venue retains authority to cancel the contract and
return the funds. A decision record carries two finality classes where this
applies, because the money can be final while the entitlement to it is not. How
long a determined outcome stays qualified is the venue's disclosure, never this
framework's judgment: where a venue publishes a contest window the position leaves
the qualified state when that window elapses, and where it publishes none the
position stays qualified indefinitely and the record says so rather than converting
an unbounded window into a finality timestamp. See
`atreides/rails/determination.py`.

**Custodial routing** is a first-class dimension, not a configuration flag. Path
selection runs across seven doctrine-defined dimensions, and Dimension 4 is
*depository membership versus sub-custodian intermediation* — weighed on operational
efficiency, counterparty-risk concentration, jurisdictional compliance, and cost.
The other six cover multi-currency rail routing, correspondent-bank coordination,
the cross-border FX leg, large-value payment-system selection at material magnitude,
Federal Reserve account operations, and cash sweep destination.

**AI-assisted, stated precisely.** Tier 1 agents are deterministic. Tier 2 agents
have bounded autonomy over a **pre-declared approved-path registry** — 22 default
paths, each carrying its eligible ISO 4217 currencies, ISO 3166-1 jurisdictions, and
the doctrine subsection that justifies its inclusion. The agent enumerates from the
registry; **it never constructs a path at decision time.** An empty match does not
become improvisation — it becomes an `EscalationRequired` with
`failed_guardrail = APPROVED_PATHS_ONLY`. There is no adaptive tier in the custody
doctrine, and nothing here updates its own decision function from experience. That
is what makes any decision deterministically replayable years later, and what keeps
ongoing monitoring tractable under the National Institute of Standards and Technology AI Risk Management Framework (NIST AI RMF) 1.0 plus Aureon doctrine.
SR 11-7 is superseded; see `doctrine/ERRATA-2026-09-SR26-2.md`.

It does not move anything itself. That constraint is the design.

> **Atreides prepares · governs · reconciles. The entitled member submits.**

The framework never holds a depository, CCP, or payment-system credential,
never submits a transaction, and never scrapes a portal. An outside
framework cannot interpose itself in a regulated member's submission — so
the seat this occupies is governance, not execution. The boundary is
enforced at the type layer rather than by convention: `InstructionPackage`
and `InstructionArtifact` both pin `is_submission` to `Literal[False]`,
which makes a submission object *unconstructible* rather than merely
discouraged.

**The CI test run is the source of truth for current counts and measured
whole-package coverage; branch-coverage floors protect Cato Cash and funding
dispositions · MIT**

This is research software with the public functional facade described below. It prepares,
governs, and reconciles settlement work, but does not hold submission credentials, connect to a
rail as an entitled member, submit instructions, or replace legal books and records.

## Maturity and criticality

The programme uses two separate descriptions. **Automation level** describes what
the software does: 1 is Observe, 2 is Compare, 3 is Recommend, 4 is Execute with
control, 5 is Exception led, and 6 is Straight through. **Criticality tier**
describes the consequence-bearing function a component would touch: Tier 0 covers
money, positions, regulatory calculations and clearing submission, Tier 1 covers
production workflow or regulated records, Tier 2 covers shared decision support,
and Tier 3 covers analysis and operator productivity. A tier is not an assurance
rating.

| Component | Automation level | Criticality tier |
|---|---:|---:|
| Customer-protection challenger engines | 2 to 3, Compare to Recommend | 0 |
| Cato Cash gate and clearing cockpit | 3, Recommend | 0 |
| Corporate actions and Options Clearing Corporation lifecycle | 2, Compare | 0 for entitlements and positions |

Every component in this table is synthetic and advisory. None meets the assurance,
operational control or authorization that its tier would require in production,
and the table makes no compliance claim.

Historical release tags `v0.1.0` through `v0.3.1` have no retained continuous-integration
evidence. Their historical build status is therefore **Indeterminate**, not proven green; no tag
has been moved or re-cut to manufacture evidence after the fact.

## Public API

`atreides.api` is the supported functional facade. It exposes the governed
verbs callers need without requiring them to construct doctrine-named agent
classes:

- obligation evaluation and preparation;
- settlement validation, emission and rail-acknowledgment recording;
- settlement-investigation assembly;
- approved-path multi-currency rail selection;
- the Cato Cash gate and funding projection.

`import atreides` continues to expose only `__version__`, avoiding eager imports
and dependency cycles. The existing domain packages remain compatibility
surfaces for their typed models and established callers:

| Import | Supported role |
|---|---|
| `atreides.contracts` | Custody objects, operations, settlement methods, finality-related profiles and authority contracts. |
| `atreides.acceptance` | Obligation evaluation and instruction preparation through `evaluate_candidate()` and `prepare_instruction()`. |
| `atreides.cockpit` | The prepare/govern/reconcile operator cycle. It never submits. |
| `atreides.messaging` | Canonical cash instructions, ISO 20022 emission, status parsing and readback reconciliation. |
| `atreides.dsor` | Append-only decision records and the `DSORStore`. |
| `atreides.escalation` | Escalation registration and acknowledgement. |
| `atreides.activation` | Advisory activation, handoff admission and supervisor outputs; authority remains human. |

Additional rail decision functions remain module-local: notably
`atreides.rails.cato_cash.evaluate()`,
`atreides.rails.funding_state.project_funding()` and the functions exported by
`atreides.rails.cns` and `atreides.rails.determination`. Until consolidation,
names explicitly declared in a module's `__all__` remain supported compatibility
imports.

`atreides.agents` is **not** a facade. Its output types and implementation
classes remain importable for compatibility, but new integrations should call
`atreides.api`. The cockpit and activation runtime do so themselves; agent names
no longer form their integration boundary. Tests, fixtures, probes under
`tools/`, and underscored names are not library API.

### Settlement-obligation acceptance boundary

The cross-domain boundary uses the frozen kernel contracts. `evaluate_candidate()`
takes a `SettlementObligationEnvelope` and the obligation payload as canonical
`bytes`; it verifies those bytes against the envelope's `payload_digest` before any
acceptance predicate runs and returns the frozen `ObligationAcceptanceRecord`.

`prepare_instruction()` takes the same frozen envelope and canonical payload bytes,
the frozen `ObligationAcceptanceRecord`, a `CashLegInstruction`, and a
`DepositoryProfile`. It verifies the payload digest before preparing and returns an
`InstructionArtifact`. `ObligationCandidate` remains an internal parse target for the
verified bytes and crosses no domain boundary.

Preparation is not submission. Atreides never submits to a rail and never holds a
submission credential; every `InstructionArtifact` fixes `is_submission` to `False`.

---

## The problem this addresses

Clearing and settlement portals are excellent at execution and silent on
governance. They show what is true and let an entitled participant act.
They do not record *why* a participant chose an action, *whose* authority
approved it, whether magnitude required additional authority, or produce a
regulator-replayable decision traced to the originating event.

That gap is the product.

The gap is widest on the **cash leg**, which is why the deepest implementation is
there. Most post-trade tooling governs the securities side and treats the money as a
consequence. A settlement has two legs; governing one and defaulting the other is a
half-governed settlement. So the cash leg is where this framework goes deepest —
funding feasibility, rail selection with finality, ISO 20022 emission — but it is
the **centre of gravity of a multi-asset layer, not its boundary.** The securities
leg, the FX leg, the custodial decision, and the cash leg all run the same gates and
land in the same decision-of-record.

---

## Where to start reading

**`pytest --hypothesis-profile=deep tests/test_properties.py`** attacks the
doctrine directly: 34 invariants - a queue is never a failure, netting
conserves quantity, unknown exposure outranks known cost, an unread rulebook
never reads as clean - checked against inputs nobody chose.

Run **`python3 tools/pipeline_probe.py`** to see twelve scenarios go end to end -
funding, gate, emitted artifact, readback, break surface - each replayed twice and
compared byte for byte. `--json` makes runs diffable across days.

Two reference documents sit under `docs/` for anyone reviewing this cold:
**[`DATA-DICTIONARY.md`](docs/DATA-DICTIONARY.md)**, generated from the models and
the actual DDL so it cannot drift, and **[`GLOSSARY.md`](docs/GLOSSARY.md)**, which
separates the vocabulary this framework consumes from the vocabulary it owns and
the vocabulary it refuses to use.

**[`docs/CASH-LEG-WALKTHROUGH.md`](docs/CASH-LEG-WALKTHROUGH.md)** follows a
single USD settlement from tasking to instruction package, stopping at every
module and naming the doctrine each decision traces to. If you are picking
this up cold, start there — it is written for someone who knows settlement
operations and wants to see whether the code earns its claims.

Three **scenario write-ups** sit alongside it, each documenting one governance decision, the operator judgment it encodes, and the consequence of the alternative:

- **[`docs/SCENARIO-FUNDING-DISPOSITION.md`](docs/SCENARIO-FUNDING-DISPOSITION.md)** - why a queued payment is not a failed payment, and the six-disposition answer to "can this leg settle at all."
- **[`docs/SCENARIO-NET-OBLIGATION-MISMATCH.md`](docs/SCENARIO-NET-OBLIGATION-MISMATCH.md)** - the reconciliation control that holds rather than choosing when the firm's obligation and the CCP's published figure disagree.
- **[`docs/SCENARIO-DSOR-LINEAGE-MISMATCH.md`](docs/SCENARIO-DSOR-LINEAGE-MISMATCH.md)** - fail-safe, not fail-open: what happens when the governance record itself is the thing that is wrong.

---

## See it running

**[aureon-production.up.railway.app/cockpit](https://aureon-production.up.railway.app/cockpit)**
— the Settlement & Custody Console. Custody is the console; it has three
elements.

| Element | What it shows |
| --- | --- |
| **Pipeline** | One custody operation through seven governance gates to an append-only decision-of-record. It stops at the first gate that holds — the agent escalates, it never deviates. Representative flow, synthetic inputs, replayed in the browser. |
| **Breaks Workbench** | The exception surface. Where a held gate lands: symptom traced to proximate cause traced to originating event, with an action trail that is appended, never overwritten. |
| **Cash Leg** | Funding feasibility → rail selection with an explicit finality class → an ISO 20022 `pacs.009.001.13` package emitted against the published schemas. Computed **server-side per request** by this package at `/api/cashleg/*` — not a scripted animation. |

The securities leg and the cash leg both run the Pipeline's gates; the Cash
Leg tab is where the money side is resolved to a rail, a finality class, and
a message. Breaks Workbench is orthogonal to both — either leg feeds it.

The console is served from the deployment repository and imports this one as
a pinned dependency. It is deliberately not vendored here: per `AUR-ADD-006`
the relationship between the two repositories is a dependency, not a copy,
and a second copy of the console is the exact duplication that determination
exists to eliminate.

---

## What is built

| Component | Module | What it does |
| --- | --- | --- |
| **Clearing Operator Cockpit** | `atreides/cockpit/` | The five-beat operator cycle: gather → validate → prepare → *(member submits)* → reconcile. Six capability primitives; no `submit` method exists. |
| **Cato Cash** — cash settlement-rail gate | `atreides/rails/cato_cash.py` | Deterministic PROCEED / HOLD / ESCALATE across Fedwire, CHIPS, FedNow, NSS, FICC/GSD, correspondent and tokenized rails. Emits a rail **and a finality class**. |
| **Intraday funding model** | `atreides/rails/funding_state.py` | Whether the leg can actually settle. Distinguishes *will queue* from *will fail* — the distinction that prevents duplicate payments. |
| **ISO 20022 emit path** | `atreides/messaging/` | Canonical settlement model → `pacs.009` + `head.001`, validated in CI against the **published ISO 20022 XSDs**. |
| **FIAT Operations Specialist** | `atreides/agents/tier2/` | Path selection across seven dimensions — rail routing, correspondent coordination, cross-border FX leg, depository vs sub-custodian, large-value payment system, Fed operations, cash sweep — under bounded-autonomy guardrails. |
| **Settlement Operations Analyst** | `atreides/agents/tier1/settlement_operations_analyst.py` | Deterministic FICC / U.S. Treasury settlement execution with write-through to the decision record. |
| **Settlement Investigation Analyst** | `atreides/agents/tier1/settlement_investigation_analyst.py` | Reconstructs a break as a provenance-cited timeline across ten evidence sources. Infers nothing — cause ranking is a separate, bounded layer. |
| **Typed custody contracts** | `atreides/contracts/` | Asset class, custody object, settlement method, failure mode, inherent safety, authority. |
| **Obligation acceptance** | `atreides/acceptance/` | Accepts, holds, rejects, or declines to decide on an obligation formed elsewhere. It does not rewrite the economics. |
| **Continuous net settlement** | `atreides/rails/cns.py` | Equities novation, netting, partial allocation, and fails. A fail is a failed net position. The module refuses to attribute that fail to one trade. |
| **Corporate actions** | `atreides/corporate_actions/` | Experimental. Lifecycle, elections, exact entitlement for the classes that module computes, a synthetic Depository Trust Company (DTC) ISO 20022 adapter (`seev.031`, `seev.033`, `seev.035`, `seev.036` at SR2025 and SR2026), and reconciliation against a movement confirmation. Nothing is transmitted. |
| **Equities books and customer protection** | `atreides/books/`, `atreides/customer_protection/` | An append-only, double-entry synthetic equities book projects its balances into reserve, net-capital and possession-or-control inputs. Unmapped Exhibit A lines remain missing and therefore HOLD. The engines remain advisory and file nothing. |
| **Customer margin** | `atreides/margin/` | Regulation T initial and payment-period calculations plus FINRA Rule 4210 maintenance margin, calls, and advisory liquidation recommendations from the equities books. |
| **Equities capacity and locates** | `atreides/equities/` | Attested account-capacity and synthetic locate documents for L.C.'s separate firm market-access gate. |
| **Decision record (DSOR)** | `atreides/dsor/` | Append-only, DTG-stamped, deterministic replay. |

> **Canonical identities.** `cato_cash` here
> (`atreides/rails/cato_cash.py`) is the in-process gate for the **cash**
> settlement rail; it emits `PROCEED` / `HOLD` / `ESCALATE` with a rail and a
> finality class. The gates in
> [br-collab/Cato-FICC-MCP](https://github.com/br-collab/Cato-FICC-MCP)
> (`cato_sec` for pre-settlement doctrine context, `get_atomic_settlement_gate`
> for `PROCEED` / `HOLD` / `ESCALATE` plus a recommended chain) govern the
> securities and tokenized settlement rail, and are separate public MCP tools.
> Cato Cash and Cato Sec are designed as counterparts and share the same OFR STLFSI4 stress
> thresholds, but they are different components answering different questions
> on different surfaces. Not interchangeable.

---

## Four properties worth checking against the code

**Fail-safe, not fail-open.** Where the gate is unavailable the answer is
HOLD. `absent_gate_decision()` is a named exported function so that "what
happens when governance did not run" is answered in one auditable place
rather than at every call site. The FIAT Operations Specialist refuses to
select a cash rail without a gate decision and returns an escalation under
`NO_SETTLEMENT_WITHOUT_LINEAGE`.

**A queued payment is not a failed payment.** On a gross-final rail an
unfunded instruction *queues* and settles when funding arrives. Classifying
that as a failure and re-issuing creates a duplicate payment — which, once
final, the settlement system cannot reverse. The funding model reports
`WILL_QUEUE` with the offset at which the shortfall clears, and
`is_failure` deliberately excludes it.

**Messages are validated against the standard, not against our opinion of
it.** `tests/fixtures/iso20022/` carries the published XSDs and the suite
validates emitted XML against them. On the first run this caught two
defects every hand-written assertion had passed: `strftime("%z")` emitting
`+0000` where `xs:dateTime` requires `+00:00`, and `Decimal.normalize()`
silently stripping cents from a settlement amount.

**Determinism.** Gates and agents make no network call, read no clock, and
hold no state. Same inputs, same decision, byte for byte — which is what
makes a decision replayable from its recorded inputs.

---

## What is *not* built, and why

Honesty about the edges is load-bearing in a framework whose product is
provable correctness.

- **Submission capability** — never. Permanent by design, not a roadmap item.
- **Depository message profiles.** The emit path is conformant to the
  **base** ISO 20022 standard. Venues constrain those schemas: which
  optional fields become mandatory, which code values are permitted, and
  crucially **which message variant applies**. The `sese` settlement
  triplet ships as both variant 001 and variant 002 and they are not
  interchangeable. Resolving that requires DTCC's *Settlement Client
  Interface ISO 20022 Mapping*, which is behind participant access.
  `DepositoryProfile` is the seam — adopting a venue profile is a fixture
  change, not a code change. `DTCC_SETTLEMENT_PENDING` and
  `FEDWIRE_PENDING` are stubs flagged `UNVERIFIED` rather than populated by
  inference; a guessed profile would look authoritative and be wrong.
- **Inbound cash readback** — the `camt` and `pacs.002` direction. Needs a
  member forwarding settlement output. Corporate-action reconciliation
  against a depository movement confirmation is a separate module and is
  built.
- **FICC GSD post-netting operations.** Treasury access assessment, novation and
  member/CUSIP/settlement-date delivery-versus-payment netting are built from the
  FICC member seat. Each position carries conserved signed par and signed settlement
  money with currency and lineage. A mixed-member request is indeterminate rather
  than being presented as an unbalanced central-counterparty view. Fails, close out,
  buy in and intraday FICC funding are not built. Synthetic FICC DVP repo now
  models start and close securities/money legs, rate/day-count interest, direct,
  sponsored (done-with and done-away), and agent access, and nets dated repo legs
  with cash Treasury positions. Synthetic GCF repo uses a separate CUSIP-less
  tri-party allocation/return path. Haircuts are inputs and member margin is
  explicitly an approximation, not FICC's VaR methodology. Repo fails, closeout,
  cross-margining, and participant submission remain unbuilt.
- **Cause diagnosis.** Evidence assembly is built; ranking causes against a
  closed inventory is specified and not yet implemented.
- **Multi-party authority ceremonies** — specified, deliberately inactive
  under the current single-operator model.

---

## Asset-class roadmap

The contracts layer is asset-class agnostic and rails are pluggable — a new
rail is a doctrine-plus-fixtures exercise, not an architecture change. The
implemented depth today is the U.S. Treasury / FICC complex, the cash leg,
equities continuous net settlement, and the corporate-action lifecycle. The
customer-protection package is an experimental challenger whose EQ-1 equities run reads
versioned projections from the same append-only books that receive settlement postings;
its public low-level API still accepts explicit inputs for isolated replay and testing. Unmapped
balances remain missing rather than being invented. The
balances, not a rail.

The build order from here is chosen so that each rail forces the
decision-of-record to prove a different finality class the doctrine already
names:

| Rail | Finality class exercised | Venue complex | Status |
| --- | --- | --- | --- |
| U.S. Treasury / FICC | GROSS_FINAL for bilateral gross; separately recorded instruction and finality after FICC netting | FICC GSD, Fedwire Securities | **Bilateral gross and member-seat FICC GSD novation/netting of both par and settlement money built**; fails, close out, buy in and intraday FICC funding not built |
| Equities | DEFERRED_NET — finality at end-of-day netting | Continuous net settlement, central depository | **Netting, fails, corporate-action overlay, append-only books, customer margin, capacity and locates built for the deterministic synthetic run**; real NSCC/DTC messaging is not built |
| Digital assets | LEDGER_FINAL — no queue; atomic DvP | Tokenized DvP; DTCC Tokenization Service-aware | Tokenized custody contracts and tokenized cash rails built; tokenized MMF with XRPL testnet DvP in Aureon; Atreides LEDGER_FINAL rail gates next. |
| Credit | Gross / deferred hybrid; TRACE reporting obligation | DTC / NSCC | Next build |
| FX | CORRESPONDENT_DEPENDENT — PvP; finality not directly observable | CLS, correspondent network | Following build |
| Event contracts | DETERMINATION_DEPENDENT — obligation-level; rail finality holds, entitlement is revocable | DCM-listed event contract venues | Contracts and gate branches built; venue profiles unpopulated |

The order is the finality taxonomy walked end to end. Status follows the same
convention as the rest of this document: a rail is Built when its gates,
contracts, and negative-path tests exist — not when a diagram does.

---

## Where this lands against the DTCC settlement transformation calendar

Context for anyone evaluating relevance rather than architecture. DTCC's published
Settlement Transformation Client Roadmap puts the participant-side work on dates:

| Date | Milestone |
| --- | --- |
| 21 Jan 2026 | PSE connectivity testing begins |
| 4 Mar 2026 | ISO 20022 Test Facility available — Deliver Orders, Payment Orders |
| 29 Apr 2026 | ISO 20022 Test Facility extended — Position Movement, Pledges, Collateral Loans |
| 6 Jul 2026 | Production connectivity testing; ISO 20022 input/output UAT in PSE and early adoption begin |
| **30 Sep 2026** | **UAT / functional testing available in PSE** — Settlement Transaction Manager, Partial Settlement, and settlement reporting (CSV through the SDX portal) |
| 13 Nov 2026 | Production availability — ISO 20022 messaging (input/output) and settlement reporting |
| Q3 2027 | Settlement Transaction Manager modernized application go-live; Partial Settlement go-live |
| Q3 2027 | Modernized Inventory Management go-live; legacy interfaces decommissioned |

*Source: DTCC, Settlement Transformation Client Roadmap, revision 2/2026, retrieved
13 Sep 2026 from [dtcc.com/Initiatives/transformation](https://www.dtcc.com/Initiatives/transformation).
Day-level dates are from the roadmap's timeline chart. DTCC's own note on the
roadmap: "The changes outlined in this Roadmap may be subject to Regulatory review
and approval, which could impact both the enhancement design and implementation
timelines."*

PSE is DTCC's participant test environment — in their words, a testing environment
that facilitates user acceptance testing without impact on live activity.

**What this framework can plausibly contribute to that window.** Two things, stated
narrowly because the honest claim is narrow.

*Pre-submission conformance.* The emit path is validated in CI against the published
XSDs, which catches a class of defect that otherwise surfaces as a depository
rejection and costs a test cycle. Two real examples from this build: a timezone
offset emitted as `+0000` where `xs:dateTime` requires `+00:00`, and a monetary
amount normalised from `1000000.00` to `1E+6`. Both look correct in a unit test.
Both fail at a venue.

*Negative-path test generation.* Testing programmes are chronically thin on failure
paths because constructing a failure deliberately is harder than constructing a
success. The gate layer enumerates its own failure space — six funding dispositions
crossed with Cato Cash's eight ordered checks, plus clearing-fund, net-obligation, and
lineage gates — so a negative test matrix can be derived from the decision space
rather than hand-written. The highest-value case in that set is `WILL_QUEUE`: a
queued gross-final instruction is **not** a failure, and a system that classifies it
as one and re-issues has created an irreversible duplicate payment.

**What it cannot contribute, and this is the more important half.** It cannot execute
a test cycle, because it does not submit — it prepares and adjudicates; the entitled
member transmits. It has never parsed a real depository readback, so it does nothing
for the inbound half of testing. And whether `pacs.009.001.13` is even the right
message against DTC's Payment Order mapping is precisely what sits behind the
participant-access documentation named above. That is an open question, recorded as
one rather than assumed away.

---

## Install and run

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest -q
```

Requires Python ≥ 3.11. Runtime dependency: `pydantic>=2.6`. `lxml` is
test-only — XSD validation runs in CI, never in the request path.

```bash
ruff check atreides tests
mypy atreides
```

---

## Architecture conventions

- **Pydantic v2** for contract types. Runtime validation is required, not
  optional.
- **Strict typing.** mypy in strict mode; no `Any` without justification.
- **Doctrine traceability.** Every non-trivial validator names the doctrine
  section that justifies it.
- **No silent failures.** The framework fails loudly toward safe states,
  never quietly toward operational continuation.
- **Every validator has a positive and a negative test.**

---

## Doctrine

The implementation is a doctrine corpus rendered as code. Every module
traces to a written commitment; code that traces to nothing is suspect. The
governing documents ship in `doctrine/`:

- `AUR-CANONICAL-001-v1_6.md` — framework architecture, governance axioms,
  authority model.
- `AUR-CUSTODY-001-v1_0.md` — custody and settlement operational doctrine:
  asset-class universe, settlement-method taxonomy, failure-mode classes,
  inherent-safety architecture.
- `AUR-COCKPIT-001-v0_1.md` — the clearing operator surface and its
  cardinal boundary.

Cash-leg specifics — `AUR-CUSTODY-CASH-001`, the rail universe, finality
classes, the Cato Cash specification and the ISO 20022 obligation — live in the
restricted doctrine repository. The walkthrough cites the relevant sections
inline so the code can be followed without it.

---

## Synthetic market and settlement-day simulator (SIM-1)

The source-only `simulator/` package generates deterministic synthetic trading and
settlement days. It has no network client: all calibration enters through one integrity-checked
local pack selected by `CFMA_DATA_URI`. The loader admits only `SYNTHETIC`, U.S. federal
government class `A`, and published New York Fed class `B` inputs, while every generated fact
remains `FACT_SYNTHETIC`. The package is excluded from the Atreides wheel, and
`ATREIDES_PROFILE=production` refuses its import.

- Pull requests run five business days across year end.
- Nightly CI runs 250 business days with the workflow run identifier as the recorded seed.
- Every saved failing seed is replayed by the nightly workflow.
- `daily-close.json`, `run-summary.json`, and `trend.json` are published to the stable
  `simulation-snapshot` branch only after a successful run.

Every document begins: `SYNTHETIC SIMULATION: invariants held on generated data; this is
not evidence of production correctness`. A green run makes no claim about a second venue,
protected quotes, best execution, options, repo, or the clearing-fund waterfall.

G1 and G2 are scenario walkthroughs; each control is simulated inside its scenario and is not
a production control. They remain candidates for separate production control work.

### Separate night scenarios (NIGHT-1)

Run every night row, including both missing-relationship paths, from the repository:

```bash
uv run --extra dev python -m simulator.night
```

The deterministic output contains venue-stated trade dates and calculated
settlement dates, market-access decisions tied to sealed orders, execution prints,
posted books, clearing responses,
owned break histories, sender Good Night Messages, and confirmations with zoned
execution times. Its active-order starting point is stage 5; this separate set
does not promote a night trade into the accepted golden path.

`--output PATH` writes the same result and refuses to overwrite different bytes
at an existing path. Publications use a new dated version and state the old figure,
new figure and reason. The Common Operating Picture reads the resulting engine
figures through a checksum-pinned local publication.

The morning margin amount is **unavailable**, not zero. The scenario shows the
actual book position and `TO_VERIFY_AGAINST_PRIMARY_TEXT` with an owner because
the pinned National Securities Clearing Corporation text establishes timing but
does not supply a complete calculation method. The overnight confirmation-date
interpretation is also explicitly unresolved; both the stated date and zoned
execution timestamp are shown.

---

## License and standing

All source code and documentation in this repository, including the files in
`doctrine/`, are licensed under the MIT License (see [LICENSE](LICENSE)). No part
of this repository is offered under any other license, agreement or
nondisclosure arrangement.

Capstone / Independent Research, Columbia University M.S. Technology Management.

Status: research prototype. There is no commercial offering.

### Personal research

This repository is personal research by Guillermo Ravelo, developed on his
own time and his own equipment. It is not affiliated with, sponsored by or
endorsed by any current or former employer, client or Columbia University.
It contains no confidential or proprietary information of any employer,
client or third party. Nothing here describes any firm's actual systems,
controls or procedures.

Data provenance is stated rather than implied. [DATA-PROVENANCE.md](DATA-PROVENANCE.md)
accounts for every input this repository distributes or reads, with its source
and licence, and gives the commands to re-run the audit. In short: the ISO 20022
schemas and three Apache-2.0 sample messages are the only third-party material
here, both redistributable; there is no market data, no security master and no
licensed identifier anywhere; and no data licensed for academic or
non-commercial use is used in, derived into, or distributed with this
repository.

*Guillermo "Bill" Ravelo · Columbia University M.S. Technology Management*
