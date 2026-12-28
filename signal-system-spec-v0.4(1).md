# Signal Generation System — Draft Spec v0.4 (approved direction)

> Status: **Architecture approved. Component designs in progress** — P1 Data Ingestion (locked, v0.2) and P2 Data Analysis (v0.1, in review) exist as separate detail docs; this spec stays the system-level source of truth.

### What changed since v0.3
- Recorded locked P1 parameters in §3: **strike window ATM ± 2**, **7-day historical backfill**, **rolling 7-day retention** for ticks/bars (paper trades persist indefinitely), expiries **derived dynamically** from the instrument master.

### What changed since v0.2
0. **Mock-exchange position daemon (P5)** — order placement never reaches the real exchange; it hits an internal mock exchange backed by the DB. A **parallel daemon** continuously marks open option positions to market against live quotes (unrealized P&L) and finalizes closed positions (realized P&L), persisting all updates.

### What changed in v0.2 (retained)
1. **P4 split into two pipelines** — `P4 RL Suggestion` (uses the P3 profile + RL to define the suggestion) and `P5 Output` (summary, validation, paper-order placement, persistence, monitoring). System is now **5 pipelines**.
2. **Trade universe fixed** — signals on **NIFTY & BankNIFTY futures**, trades **executed on options** (strike selection added to P4).
3. **Feature 1 now closes the full loop** — ingest → … → **place a paper order** (mock exchange, hardcoded min size = 1 lot), every paper trade saved to DB. Supervised-only still.
4. **Swappable broker** — an Exchange/Order-Management interface with a **PaperBroker (mock)** now and a **LiveKiteBroker** later, so auto-execution is a config flip, not a rewrite.
5. **Assumptions A1–A7 resolved** (see §3) — multi-timeframe (1H/15m/5m), single user, local Ubuntu dev → cloud later, paper-on-live as primary mode across multiple instruments for learning.

---

## 1. Target architecture — 5 pipelines

```
Kite Connect  (NIFTY & BankNIFTY futures  +  option quotes for traded strikes)
     │
     ▼
[P1] DATA INGESTION
     • feed handlers • normalization • time & sequencing • quality control • buffering/queue
     • multi-timeframe bars: 1H / 15m / 5m   • instrument & option-chain manager
     │
     ▼
[P2] DATA ANALYSIS
     ├─ (A) SUPERVISED  → buy/sell/hold recommendation + confidence
     └─ (B) UNSUPERVISED → market structure / regime → risk band + probability of success
     │
     ▼
[P3] DATA PROFILING
     • fuse (A)+(B) into one decision profile = the STATE the RL consumes
     • builds profiles for RL + packages unsupervised structure
     │
     ▼
[P4] RL SUGGESTION
     • consume profile, apply loss-minimizing policy
     • decide: action, OPTION STRIKE selection (CE/PE, expiry), position size, target RRR
     │
     ▼
[P5] DATA OUTPUT
     • assemble summary/signal object • validation & risk caps
     • ORDER MANAGEMENT via Exchange interface:
         ─ PaperBroker (mock exchange, fills against live option quotes)   [now]
         ─ LiveKiteBroker (real auto-execution)                            [later, config flip]
     • POSITION VALUATION DAEMON (parallel process):
         marks open paper positions to market vs live option quotes (unrealized P&L),
         finalizes closed positions (realized P&L) — all updates persisted
     • persist ALL paper trades • dispatch/notify • monitoring
     │
     └──► internal order book + positions kept in sync with live market data
```

| Pipeline | Purpose |
|---|---|
| **P1 Ingestion** | Stream NIFTY/BankNIFTY futures + option quotes from Kite; normalize, sequence, QC, buffer; build 1H/15m/5m bars; manage instrument & option-chain master |
| **P2 Analysis** | (A) supervised buy/sell + confidence; (B) unsupervised market-structure/regime → risk band + probability of success |
| **P3 Profiling** | Fuse A+B into the decision **profile** (the RL state); package structure & risk/prob |
| **P4 RL Suggestion** | RL policy → action + **option strike** + position size + target RRR (loss-minimizing) |
| **P5 Output** | Summary, validation, **paper/live order placement** via swappable broker, persistence, monitoring |

---

## 2. Learning layers grow as scrum increments (not all at once)

1. **Supervised only** → first MVP, **full loop with paper trading**.
2. **+ Unsupervised** market structure → context & gating.
3. **+ RL** → optimal strike, position size, RRR.
4. **Live-execution readiness** → real broker, HITL enforcement, risk controls.

Each feature runs end-to-end on its own.

---

## 3. Assumptions — RESOLVED

| # | Decision |
|---|---|
| **A1** | Signals on **NIFTY & BankNIFTY futures**; trades **executed on options**. Ingestion also subscribes to **option quotes at ATM ± 2 strikes** so the paper broker can fill realistically. Expiries are **derived dynamically from the instrument master**, not hardcoded. |
| **A2** | Goal: **2–3 high-probability trades**. Multi-timeframe **1H + 15m + 5m** confluence. |
| **A3** | **Auto-execution is in scope later** — code now with a broker interface; live impl ships in a later feature. |
| **A4** | **Single user** (acts as trader + quant + operator). Auth kept minimal; Kite token lifecycle still essential. |
| **A5** | Analysis = **supervised buy/sell** + **unsupervised market structure**; **P3 profiling builds the profiles the RL consumes**. Confirmed. |
| **A6** | **Dev = local Ubuntu laptop**; **containerized from day 1** for clean portability to cloud (AWS) later. |
| **A7** | **Paper trading on live data is the primary mode** — no real orders yet; an **internal order book synced to live market data mocks the exchange**. Run across **multiple instruments/scrips concurrently to generate learning data** for the RL. All paper trades persisted. |
| **A8** | **Data retention:** **7-day historical backfill** on warm-up; **rolling 7-day window** for ticks/bars (older raw data dropped). **Paper trades persist indefinitely** and are unaffected. |

---

## 4. Component classification template (to be filled after your nod — confirmed format)

| Component | REST API | Business logic | Database | Session mgmt | AuthN/AuthZ | GUI | Human-in-the-loop | Server infra |
|---|---|---|---|---|---|---|---|---|
| *(ex.)* Kite Feed Handler | No (outbound WS/REST client) | Yes — subscribe, reconnect, backfill | Tick cache → TSDB | Yes — Kite token lifecycle | Service identity | Health tile | No | Container (Docker on Ubuntu → ECS/EKS) |
| *(ex.)* PaperBroker / Mock Exchange | Internal API | Yes — order book, fills vs live quotes | Orders & fills table | n/a | Service identity | Positions view | Gate **off** in paper mode | Container |
| *(ex.)* Position Valuation Daemon | No (internal) | Yes — MTM open positions, realize on close | Positions & P&L tables | n/a | Service identity | Feeds live P&L tiles | No | Container (long-running daemon) |
| *(ex.)* Order Approval UI | Yes (BFF) | Light | Reads signals/orders | Local session | Single-user login | Full screen | **Yes** (enforced for live) | Container (web) |

---

## 5. User stories → Features (roadmap)

> Single operator-user wears all hats. `[P1–P5]` tags pipeline; `[X]` = cross-cutting.

### FEATURE 1 — Supervised MVP, full paper-trading loop 🎯
*Outcome: live NIFTY/BankNIFTY futures flow all the way to an automatically placed **paper order** on an option, hardcoded min size (1 lot), every trade saved.*

- **F1-01 [P1]** Authenticate to Kite and keep the session/token valid so the feed stays live.
- **F1-02 [P1]** Subscribe to NIFTY & BankNIFTY futures **and option quotes for traded strikes**.
- **F1-03 [P1]** Normalize ticks to a canonical schema; stamp & sequence in order.
- **F1-04 [P1]** Run basic QC (gaps/dupes/stale) and buffer to a queue.
- **F1-05 [P1]** Build **1H, 15m, 5m** bars from the tick stream.
- **F1-06 [P1]** Maintain instrument/option-chain master (expiries, strikes, lot sizes).
- **F1-07 [P2]** Compute the defined feature set across the three timeframes.
- **F1-08 [P2]** Run the **supervised model** → buy/sell/hold + confidence.
- **F1-09 [P3]** Wrap signal + confidence into a minimal **decision profile**.
- **F1-10 [P4]** Simple rule maps a directional signal → an option (CE/PE, ATM/near, current expiry) — RL stubbed for now.
- **F1-11 [P4]** Set **hardcoded minimum position size (1 lot)** and a default target RRR.
- **F1-12 [P5]** Validate the suggestion against basic risk caps.
- **F1-13 [P5]** Place a **paper order** via the **PaperBroker (mock exchange)**, filled against live option quotes; maintain an internal order book in sync with market data.
- **F1-14 [P5]** Persist **every paper trade** (entry/exit, fills, P&L, full lineage inputs→signal→order) to the database.
- **F1-14b [P5]** A parallel **position-valuation daemon** continuously marks open paper positions to market against live option quotes (unrealized P&L) and finalizes realized P&L on exit; all updates persisted.
- **F1-15 [P5]** Run paper trading across **multiple instruments concurrently** to generate learning data.
- **F1-16 [P5]** Basic dashboard: live signals, open paper positions, trade log, running P&L.
- **F1-17 [X]** Single-user login; Kite token lifecycle managed.
- **F1-18 [X]** Health/heartbeat per pipeline stage.
- **F1-19 [X]** Broker is behind an **Exchange interface** (PaperBroker now, LiveKiteBroker pluggable later) — auto-execution designed for, disabled.

### FEATURE 2 — Unsupervised market-structure layer
*Outcome: paper trades now gated/contextualized by regime, risk band, probability of success.*

- **F2-01 [P2]** Unsupervised regime/structure detection → regime label + stability.
- **F2-02 [P2]** Estimate **risk band** and **probability of success** from structure.
- **F2-03 [P2]** Filter/gate down-weights or suppresses signals in unfavorable regimes (helps target the 2–3 high-prob trades).
- **F2-04 [P3]** Profile builder **fuses** supervised signal + regime + risk/prob into a richer RL state.
- **F2-05 [P5]** Dashboard shows regime, risk band, probability beside each trade.
- **F2-06 [X]** Monitor structure-model drift/quality.

### FEATURE 3 — RL policy layer (strike, sizing, RRR)
*Outcome: RL replaces the simple rules — chooses option strike, position size, and dynamic RRR to minimize loss; trained on the accumulated paper-trade data.*

- **F3-01 [P4]** Train an **RL policy offline** on persisted paper trades with a loss-minimizing objective; register the model.
- **F3-02 [P4]** Serve the RL policy for **online inference** on the decision profile.
- **F3-03 [P4]** Policy outputs final **action + option strike + position size + target RRR**.
- **F3-04 [P4]** Hard risk constraints **override** RL output (caps, max exposure).
- **F3-05 [P5]** Dashboard shows RL rationale (why this strike/size/RRR).
- **F3-06 [P4]** Backtest/evaluate a candidate policy on historical/paper data before promoting it.

### FEATURE 4 — Live-execution readiness + operate/observe/control
*Outcome: ready to flip from paper to live, safely and observably.*

- **F4-01 [P5]** Implement **LiveKiteBroker** behind the same Exchange interface; config flip paper↔live.
- **F4-02 [P5]** **HITL approval enforced for live orders** (bypassable only in paper-learning mode).
- **F4-03 [X]** Risk controls: kill switch, exposure/limit guards, daily loss limit.
- **F4-04 [X]** Full metrics, latency SLAs, alerting per pipeline.
- **F4-05 [X]** Immutable audit trail of every suggestion, order, and approval.
- **F4-06 [P1–P5]** Replay/backtest harness over historical data through the full pipeline.
- **F4-07 [X]** Model registry + retraining/promotion workflow for supervised, unsupervised, and RL models.

---

## 6. Confirm to proceed

Please confirm:
1. **5-pipeline architecture** with the P4/P5 split (§1).
2. **Resolved assumptions** A1–A7, incl. the option-quote ingestion refinement (§3).
3. **Feature 1 = full paper-trading loop, supervised-only, 1-lot, all trades persisted** (§5).

On your nod I'll build the **Data Ingestion (P1) component-level design** first, get it reviewed, then P2 → P3 → P4 → P5.
