# P1 — Data Ingestion · Component-Level Design v0.2 (decisions locked)

> Locked: **strike window = ATM ± 2**; **Kite Connect paid API = confirmed**; **history backfill = last 7 days**; **retention = rolling 7-day window** for ticks/bars (paper trades persist indefinitely in P5). Expiries are **derived dynamically from the instrument master**, not hardcoded.


> Scope: everything from Kite Connect down to a clean, sequenced, quality-checked multi-timeframe stream + bars handed to P2 (Analysis). Universe: **NIFTY & BankNIFTY futures + option quotes for traded strikes**. Dev target: **local Ubuntu, containerized (Docker Compose) → cloud later**. Mode: **paper-on-live**, single user.

---

## 1. Data flow inside P1

```
Kite (daily manual login → access token)
        │
   [C1] Kite Session/Auth Manager ──► token shared to feed clients
        │
   [C2] Instrument & Option-Chain Manager ──► resolves tokens to subscribe
        │                                       (futures + chosen option strikes)
        ▼
   [C3] Feed Handlers  (WebSocket live ticks  +  REST backfill/historical)
        │
        ▼
   [C4] Normalization ──► canonical tick schema
        │
        ▼
   [C5] Time & Sequencing ──► ordered, de-laned, monotonic seq
        │
        ▼
   [C6] Quality Control ──► gap/dup/stale/outlier/halt handling
        │
        ├──► [C7] Bar Builder (1H / 15m / 5m OHLCV, per instrument)
        │
        ▼
   [C8] Buffer / Queue  (durable, replayable, backpressure)
        │
        ▼   (consumed by P2 Analysis)
   [C9] Ingestion Store (tick cache + time-series DB + instrument master)
        ▲
   [C10] Ingestion Health/Monitor (lag, tick-rate, heartbeat)
```

---

## 2. Components

**C1 · Kite Session / Auth Manager** — Performs the Kite Connect login flow, exchanges request token for the daily access token, stores it securely, and shares it with feed clients; detects expiry and prompts re-login. *Kite tokens expire daily (~early morning), so a once-a-day human login is unavoidable.*

**C2 · Instrument & Option-Chain Manager** — Pulls the Kite instrument master; resolves NIFTY/BankNIFTY **futures** contracts and the relevant **option chain at ATM ± 2 strikes**. Active expiries are **read dynamically from the instrument master** (so the system stays correct as NSE expiry rules change) rather than hardcoded. Produces the subscription list for C3 and the contract metadata everyone downstream needs.

**C3 · Feed Handlers** — Maintains the Kite **WebSocket** for live ticks (futures + selected option strikes) with auto-reconnect/resubscribe; uses **REST** for historical backfill and warm-up. The only component talking to Kite for data.

**C4 · Normalization** — Converts raw Kite payloads into one canonical internal tick schema (token, symbol, ltp, bid/ask, volume, OI, exchange timestamp, ingest timestamp).

**C5 · Time & Sequencing** — Orders events by exchange timestamp in IST, handles late/out-of-order ticks, assigns monotonic sequence numbers, and provides a single clock reference for the system.

**C6 · Quality Control** — Detects and flags/drops gaps, duplicates, frozen/stale prints, outliers/spurious values, and handles circuit/halt states so bad data never reaches analysis.

**C7 · Bar Builder (multi-timeframe)** — Aggregates clean ticks into **1H, 15m, 5m** OHLCV(+OI) bars per instrument, emitting both rolling (in-progress) and closed bars.

**C8 · Buffer / Queue** — Durable, replayable buffer decoupling ingestion from P2; provides backpressure and a replay window for recovery/backtest seeding.

**C9 · Ingestion Store** — Time-series store for ticks/bars + relational store for the instrument master and session state; the system's raw-data system of record.

**C10 · Ingestion Health/Monitor** — Tracks feed connectivity, tick-rate, processing lag, and bar-close timeliness; raises alerts and feeds health tiles.

---

## 3. Component classification (the 8 dimensions)

| Component | REST API | Business logic | Database | Session mgmt | AuthN / AuthZ | GUI | Human-in-the-loop | Server infra |
|---|---|---|---|---|---|---|---|---|
| **C1 Kite Session/Auth** | Small internal API + Kite callback endpoint | Token exchange, expiry watch, secure store | Encrypted token + session state (Postgres) | **Core** — owns the daily Kite token lifecycle | Holds Kite API key/secret; service identity | Login prompt + token-status tile | **Yes** — daily manual login / TOTP to mint token | Container (small, always-on) |
| **C2 Instrument/Option-Chain** | Internal API (query contracts) | Resolve futures/expiry, build option chain, pick strikes to subscribe | Instrument master + chain snapshots (Postgres) | Uses C1 token | Service identity | Read-only contract view | Optional — confirm strike-window config | Container (scheduled + on-demand) |
| **C3 Feed Handlers** | No (outbound WS + REST client) | Subscribe/reconnect/resubscribe, backfill orchestration | Writes raw ticks to cache/TSDB | Uses C1 token; manages WS session | Service identity | Connection-status tile | No (auto) | Container — **long-running** (the one truly always-on process) |
| **C4 Normalization** | No (in-stream) | Map raw → canonical schema | Pass-through (may cache) | Stateless | Service identity | None | No | Container (stream stage) |
| **C5 Time & Sequencing** | No (in-stream) | Ordering, late-tick handling, seq numbers, IST clock | Optional sequence checkpoint | Stateless w/ checkpoint | Service identity | None | No | Container (stream stage) |
| **C6 Quality Control** | No (in-stream) | Gap/dup/stale/outlier/halt detection & flagging | QC flags/metrics (TSDB) | Stateless | Service identity | QC-status tile | Optional — review flagged data | Container (stream stage) |
| **C7 Bar Builder** | Internal API (fetch bars) | Tick→OHLCV(+OI) for 1H/15m/5m, rolling + closed | Bars table (TimescaleDB) | Per-instrument rolling state | Service identity | Charts read from here | No | Container (stream stage) |
| **C8 Buffer / Queue** | No (broker protocol) | Durable buffer, backpressure, replay window | Stream log (Redis Streams / Kafka) | Consumer offsets/groups | Service identity | Lag tile | No | Container (broker) |
| **C9 Ingestion Store** | Query API via services | Retention, partitioning, indexing | **Core** — TimescaleDB (ticks/bars) + Postgres (master/session) | n/a | DB credentials / service identity | Backs all data views | No | Container locally → managed DB (RDS/Timescale) in cloud |
| **C10 Health/Monitor** | Metrics/health API | Connectivity, tick-rate, lag, bar-timeliness checks | Metrics store (Prometheus/TSDB) | n/a | Service identity | **Yes** — ingestion health dashboard | Alerts notify the user | Container (sidecar/service) |

*Note: C4–C7 are logically distinct but, for the MVP on a laptop, can run as **stages inside one ingestion service container**; the design keeps them separable so they can split into independent containers/services in cloud.*

---

## 4. Cross-cutting choices for P1

- **Language/SDK:** Python with Kite's official `pykiteconnect` (`KiteTicker` for WS, `KiteConnect` for REST/historical) — aligns with the downstream ML stack.
- **Time-series DB:** TimescaleDB (Postgres extension) — one engine for both bars/ticks and relational master data on a laptop; clean path to managed Postgres in cloud. **Retention: a 7-day rolling window** via Timescale retention policies (older chunks auto-dropped).
- **Buffer:** Redis Streams for the MVP (light, replayable); swap to Kafka/Redpanda if/when throughput or multi-consumer fan-out demands it.
- **Packaging:** Docker Compose on Ubuntu (services + Timescale + Redis) → portable to ECS/EKS + RDS/ElastiCache later. **No EC2 needed early**; the only future EC2 case is a small always-on host for a low-latency persistent WS feed.
- **Single-user auth:** user-facing auth is minimal (local login). The auth that actually matters here is **Kite token lifecycle** in C1.

---

## 5. The two human-in-the-loop points in P1 (everything else is automatic)

1. **C1 daily Kite login/TOTP** — required by Kite; one human action per trading day to mint the access token.
2. **C2 strike-window / instrument config** — optional human confirmation of which option strikes to track (else default ATM ± N).

---

## 6. P1 acceptance (maps to Feature 1 stories F1-01…F1-06)

- Live ticks for NIFTY & BankNIFTY futures **and** the chosen option strikes flow in continuously.
- Ticks are normalized, ordered, and quality-checked; bad data is flagged/dropped.
- 1H / 15m / 5m bars build correctly (rolling + closed) per instrument.
- A downstream consumer (P2) can read a clean, ordered stream from the buffer, with replay available.
- Health dashboard shows feed status, tick-rate, and lag; daily token status is visible.

---

## 7. Decisions locked (was: open questions)

1. **Strike window** — **ATM ± 2** strikes per index; expiries derived live from the instrument master.
2. **History depth** — **7 days** backfill on warm-up.
3. **Retention** — **rolling 7-day window** for ticks/bars; older raw data dropped. *Paper trades are persisted indefinitely in P5 and are unaffected.*
4. **Kite Connect API** — paid access **confirmed**.

On your review of P1, I'll proceed to the **P2 Data Analysis** component design.
