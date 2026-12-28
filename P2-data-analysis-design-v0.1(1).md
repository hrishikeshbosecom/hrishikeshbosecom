# P2 — Data Analysis · Component-Level Design v0.1 (for review)

> Scope: consume the clean multi-timeframe stream/bars from P1 and produce, per opportunity, **(A) a supervised buy/sell/hold signal + confidence** and **(B) an unsupervised market-structure read → regime + risk band + probability of success**, gated down to the **2–3 high-probability trades** you want. Output feeds **P3 Profiling**.
> Increment note: **Feature 1 (MVP) lights up only the supervised path (C1–C4, C8, C10)**. The unsupervised path (C5–C6) and regime-aware gate (C7) arrive in **Feature 2**.

---

## 1. Data flow inside P2

```
        from P1 buffer (clean ticks + 1H/15m/5m bars)
                         │
                         ▼
                 [C1] Feature Builder ──────────► [C2] Feature Store
                         │                              (online + offline parity)
         ┌───────────────┴───────────────┐
         ▼                                ▼
 (A) SUPERVISED PATH              (B) UNSUPERVISED PATH        [Feature 2]
 [C3] Alpha Model (inf.)          [C5] Regime / Structure Detector
   → buy/sell/hold + conf            → regime label + stability
         │                                ▼
 [C4] Signal Combine              [C6] Risk & Probability Estimator
   (multi-TF / multi-model)          → risk band + P(success)
         │                                │
         └──────────────┬─────────────────┘
                        ▼
                 [C7] Filter / Gate  (regime-aware, confluence, dedupe → 2–3 trades)
                        │
                        ▼
                qualified opportunities ──► P3 Profiling

 supporting: [C8] Model Serving Runtime · [C9] Model Registry (ref) ·
             [C10] Analysis Store · [C11] Analysis Health/Monitor
```

---

## 2. Components

**C1 · Feature Builder** — Engineers the feature set from P1 bars/ticks across **1H/15m/5m**: technical indicators, price/volume microstructure, **OI-based** option-flow features, and **cross-timeframe confluence**. Emits aligned feature vectors per instrument/timestamp. *Active in F1.*

**C2 · Feature Store** — Persists and serves features so **online inference and offline training use identical definitions** (no train/serve skew). Backs both the live path and later RL/model training. *F1.*

**C3 · Supervised Alpha Model (inference)** — The buy/sell/hold classifier/regressor producing a directional call + **confidence** per opportunity. Versioned, served via C8. *F1.*

**C4 · Signal Combine** — Fuses multi-timeframe and/or multi-model outputs into one directional signal + strength (e.g., requiring 1H/15m/5m agreement). *F1.*

**C5 · Regime / Structure Detector (unsupervised)** — Clustering/HMM-style model over features → **regime label + stability/transition** read of market structure. *F2.*

**C6 · Risk & Probability Estimator** — From structure + signal context, derives a **risk band** and **probability of success**. *F2.*

**C7 · Filter / Gate** — Applies regime-aware gating, confluence thresholds, and dedup/cool-down to cut noise down to the **2–3 high-probability trades**. In F1 it runs as a simple confidence/confluence threshold; in F2 it becomes regime-aware. *F1 (basic) → F2 (regime-aware).*

**C8 · Model Serving Runtime** — Hosts the ML models (supervised now; unsupervised later) for low-latency inference; loads versions from the registry. *F1.*

**C9 · Model Registry (reference)** — Versioned models + promotion workflow. Shared cross-cutting capability; detailed under Feature 4. *Referenced from F1.*

**C10 · Analysis Store** — Persists features, signals, regime labels, risk/probability per timestamp — the lineage P3 consumes and the dataset later models/RL train on. *F1.*

**C11 · Analysis Health/Monitor** — Tracks inference latency, signal rate, and (F2+) model drift/quality. *F1.*

---

## 3. Component classification (the 8 dimensions)

| Component | REST API | Business logic | Database | Session mgmt | AuthN / AuthZ | GUI | Human-in-the-loop | Server infra |
|---|---|---|---|---|---|---|---|---|
| **C1 Feature Builder** | Internal API (compute/fetch features) | **Core** — multi-TF feature engineering, OI & confluence | Writes to Feature Store | Stateless w/ rolling windows | Service identity | Feature/indicator view | No | Container (stream consumer) |
| **C2 Feature Store** | Query API (online) | Online/offline parity, point-in-time reads | **Core** — features table (Timescale/Parquet) | n/a | Service identity / DB creds | Backs feature views | No | Container → managed store in cloud |
| **C3 Alpha Model (sup.)** | Inference endpoint (via C8) | Predict buy/sell/hold + confidence | Reads features; logs preds | Stateless inference | Service identity | Shows prediction + confidence | Optional — approve model version | Container (CPU fine for MVP) |
| **C4 Signal Combine** | Internal API | Multi-TF / multi-model fusion rules | Logs combined signal | Stateless | Service identity | Combined-signal view | No | Container (stage) |
| **C5 Regime Detector** *(F2)* | Inference endpoint (via C8) | Unsupervised clustering/HMM → regime + stability | Reads features; writes labels | Stateless inference | Service identity | Regime overlay | Optional — approve model version | Container (CPU; GPU optional for training) |
| **C6 Risk & Prob Estimator** *(F2)* | Internal API | Risk band + P(success) from structure | Writes risk/prob | Stateless | Service identity | Risk/prob tile | No | Container (stage) |
| **C7 Filter / Gate** | Internal API | Regime-aware gating, confluence, dedupe/cool-down | Logs gate decisions | Stateless w/ cool-down state | Service identity | Shows why a signal passed/blocked | Optional — tune thresholds | Container (stage) |
| **C8 Model Serving Runtime** | **Yes** — inference API | Load/serve versioned models, batching | Reads model artifacts | Per-request | Service identity / internal authz | None (infra) | No | Container (model server) |
| **C9 Model Registry** *(ref)* | Yes — registry API | Versioning, lineage, promotion gates | **Core** — registry DB + artifact store | n/a | Role-gated promotion | Registry view | **Yes** — approve promotion (F4) | Container → object store in cloud |
| **C10 Analysis Store** | Query API | Retention, indexing of signals/labels | **Core** — Postgres/Timescale | n/a | DB creds / service identity | Backs analysis views | No | Container → managed DB in cloud |
| **C11 Health/Monitor** | Metrics/health API | Latency, signal-rate, drift (F2+) | Metrics store | n/a | Service identity | **Yes** — analysis dashboard | Alerts notify user | Container (service) |

---

## 4. Cross-cutting choices for P2

- **Compute:** CPU is sufficient for MVP inference (supervised model can be gradient-boosted trees or a small NN). **GPU is optional and only for training** later (esp. RL in P4); inference stays CPU on the laptop.
- **Train/serve parity:** the Feature Store (C2) is the single source of feature definitions for both live inference and offline training — this matters a lot once the RL trains on accumulated paper trades.
- **Model lifecycle:** models are versioned in the registry (C9); promotion to "serving" is the one place a human gate makes sense, deferred to Feature 4.
- **Packaging:** all P2 services are containers in the same Docker Compose stack as P1; analysis reads P1's buffer and writes its own Analysis Store.

---

## 5. Human-in-the-loop points in P2

1. **Model promotion** (C9) — approving a new supervised/unsupervised model version before it serves live. Optional in MVP, formalized in F4.
2. **Gate threshold tuning** (C7) — occasional human adjustment of confluence/confidence thresholds. Everything else is automatic.

---

## 6. P2 acceptance

- **F1 (supervised):** features build across 1H/15m/5m; the alpha model emits buy/sell/hold + confidence; signal-combine + basic gate produce a small set of qualified opportunities handed to P3; all of it persisted with lineage.
- **F2 (unsupervised):** regime/structure labels + risk band + probability of success are produced and the gate becomes regime-aware, tightening toward 2–3 high-probability trades.

---

## 7. Open questions for your review (P2 only)

1. **Supervised target/label** — what is "buy/sell/hold" trained against (e.g., forward N-bar return beating a threshold, or a defined trade outcome)? This defines the dataset.
2. **Confluence rule** — must all three timeframes (1H/15m/5m) agree, or is it weighted? This drives C4 and the gate.
3. **Cold start** — for F1, do we begin with a simple rule/heuristic alpha model and replace it with a trained one once paper-trade data accrues, or train upfront on the 7-day history + Kite historical?
4. **OI/option-flow features** — include option-chain OI/IV features in C1 from the start (you already ingest ATM±2 quotes), or add later?

On your review of P2, I'll proceed to the **P3 Data Profiling** component design.
