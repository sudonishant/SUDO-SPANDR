# 🛡️ SUDO SPANDR — SentinelMail Forensic Ecosystem 

> **Current React workspace:** read [Evidence map, formal dossier and REA deep inspection](docs/EVIDENCE_DOSSIER_REA.md) and [Agent PC and Fieldwork UI redesign](docs/AGENT_PC_REDESIGN.md) for the implemented, tested behavior and deployment boundaries. Older legacy narrative below is not, by itself, evidence that a capability is configured, certified, or available in the current deployment.

### Advanced Multi-Vector Email Forensics, Geodesic Trajectory Radar, Threat Attribution Graph & Air-Gapped Sandbox
**Smart India Hackathon (SIH) 2026 | Problem Statement #26106**

🌐 **Live Deployments:** [sudospandrsce.vercel.app](https://sudospandrsce.vercel.app) · [cybersquadsce.vercel.app](https://cybersquadsce.vercel.app)  
⛓️ **Evidence Notary Adapter:** [contracts/EvidenceNotary.sol](contracts/EvidenceNotary.sol) · SHA-256 Merkle Proofs (ISO/IEC 27037)  
📜 **Demo Kit:** [demo/DEMO_SCRIPT_4MIN.md](demo/DEMO_SCRIPT_4MIN.md) · [demo/JUDGE_QA.md](demo/JUDGE_QA.md)

![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)
![Python: 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue.svg)
![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688.svg)
![Legal Compliance](https://img.shields.io/badge/Compliance-Section%2065B%20IEA%20%2F%20BSA%20Sec%2063-emerald.svg)
![Graph Database](https://img.shields.io/badge/Attribution-Neo4j%20Cypher%20%2B%20STIX%202.1-purple.svg)
![Sandbox](https://img.shields.io/badge/Sandbox-Air--Gapped%20noVNC%20Chromium-orange.svg)

---

## 📌 Executive Summary

**SUDO SPANDR SentinelMail** is an email evidence-triage workbench for analysts. Its browser and backend paths provide heuristic parsing and static inspection; configured integrations may add capabilities, but availability depends on deployment configuration.

**Current capability boundaries:** browser-side authentication results are shown as reported/unverified and do not change the score. The public serverless URL analyzer evaluates URL structure only and does not resolve or fetch user-supplied URLs. Scores are heuristic triage values—not probabilities, safety verdicts, legal certification, or proof of sender identity. Reports are analyst working documents, not court certificates. Optional backend services must be configured and independently verified before their output is treated as live evidence.

The sections below include historical design context and are not a deployment guarantee. For current, verified behavior, use the implementation notes linked at the top and the capability status returned by the deployment.

---

## 🏗️ Architectural Flow & Forensic Pipeline

```
                              [ INTAKE MODES ]
     ┌──────────────────┬─────────────────┬──────────────────┬─────────────────┐
     │   Mode 1: EML    │  Mode 2: Text   │ Mode 3: Carve    │ Mode 4: Safe    │
     │   / MSG File     │  / RFC Headers  │ Standalone File  │ URL Detonator   │
     └────────┬─────────┴────────┬────────┴────────┬─────────┴────────┬────────┘
              │                  │                 │                  │
              ▼                  ▼                 ▼                  ▼
       [RFC 5322 Core]    [Header Engine]   [Magic Byte Carve]  [Isolated noVNC]
     (Received, DKIM, SPF) (From/Reply-To)  (Entropy, Hashes)   (Chromium Sandbox)
              │                  │                 │                  │
              └────────┬─────────┴─────────────────┴──────────────────┘
                       ▼
         [ 🧠 DETERMINISTIC MULTI-VECTOR TRIAGE ENGINE ]
       ┌───────────────────────────────────────────────────────┐
       │ • Cryptographic Auth (SPF / DKIM / DMARC Alignment)   │
       │ • Envelope Domain Mismatch & BEC Forgery Heuristics   │
       │ • Container-Aware Shannon Entropy (0 - 8 Scale)       │
       │ • Origin MTA & Tor Exit / VPN Node Identification    │
       │ • Phishing NLP & Urgency Extortion Pattern Analysis   │
       └───────────────────────┬───────────────────────────────┘
                               │
       ┌───────────────────────┼───────────────────────────────┐
       ▼                       ▼                               ▼
[ 🛰️ Geodesic Flight    [ 🕸️ Neo4j Topology &     [ ⛓️ Section 65B Legal ]
     Radar Radar ]         STIX 2.1 Graph ]          Chain-of-Custody
  • Chronological Hops   • Clustered Entities     • SHA-256 Merkle Proof
  • BGP ASN / Country    • Relationships Badges   • Smart Contract Ledger
  • Parabolic Arcs       • Cypher / STIX Export   • Court Certificate
```

---

## 🚀 Historical Design Narrative (Not a Current Deployment Guarantee)

The following section preserves earlier project goals and feature descriptions. Do not treat its claims, sample weights, diagrams, legal language, or deployment details as a statement that a feature is currently implemented, enabled, independently verified, or available in production.

### 1. Multi-Vector Intake Engine (4 Specialized Ingestion Modes)

The system provides 4 dedicated intake channels tailored to how digital evidence is acquired in the field:

1. **Mode 1: Complete `.EML` / `.MSG` Transport Stream**
   - Ingests raw RFC 5322 / RFC 2822 email files and binary Outlook `.msg` files.
   - Deconstructs boundary structures, MIME attachments, multipart alternate bodies, and the complete transport header chain.
   - Generates the full comprehensive court-admissible forensic dossier report (`#results-view`).

2. **Mode 2: Standalone RFC 5322 Text / Header Analysis**
   - **Dedicated In-Tab Inspection Panel (`#raw-text-results`)**: Does **not** trigger the full whole-email court dossier, keeping the analyst focused purely on header integrity.
   - **Zero False-Missing Deductions**: When an investigator pastes raw headers or an email address, the system marks *Sender Identity Provided* (`0 pts`). It never penalizes for missing DKIM signatures or absent transport headers in raw text.
   - **Targeted Threat Ledger**: Evaluates real observed anomalies:
     - `From:` vs `Reply-To:` domain mismatch (Business Email Compromise).
     - `Message-ID:` domain forgery against sender identity.
     - Known fake online mailers (e.g., `emkei.cz`, `anonymailer`).
     - Malicious phishing keywords and social engineering cues.

3. **Mode 3: Standalone Attachment File Carver & Static Byte Disassembly**
   - **Dedicated In-Tab Disassembly Panel (`#attach-disassembly-results`)**: Analyzes suspicious binaries or documents without requiring a parent email.
   - **True Magic Bytes vs Extension Spoofing**: Reads the raw binary header bytes (e.g., `%PDF-` `25 50 44 46`, `PK\x03\x04` for Office documents, `MZ` for PE executables, `\x7fELF` for Linux binaries) to unmask double extensions like `invoice.pdf.exe`.
   - **Container-Aware Shannon Entropy ($0.0 - 8.0$)**:
     - Mathematical Entropy Formula:
       $$H(X) = -\sum_{i=1}^{n} P(x_i) \log_2 P(x_i)$$
     - **False 90 Score Bug Solved**: Legitimate compressed formats (`.pdf`, `.docx`, `.zip`, `.png`, `.jpg`) naturally exhibit high entropy ($7.2 - 7.8$) due to stream compression (Deflate/zlib/JPEG). The engine verifies magic bytes and structural safety, recognizing expected container compression (`0 pts`).
     - Flags high entropy as malicious *only* when combined with executable headers or uncompressed container formats (indicating UPX packers, encrypted payloads, or shellcode).
     - Normal clean files score **0 / 100 (SAFE / BENIGN)**.
   - **Cryptographic Fingerprinting**: Computes SHA-256 digests in real-time.

4. **Mode 4: Air-Gapped Safe URL Detonator & Isolated Chromium Sandbox**
   - Launches an interactive, live, containerized Chromium browser inside an isolated Xvfb display connected over web sockets (noVNC).
   - Allows investigators to safely detonate phishing links, AiTM reverse proxies, and credential harvesters with zero risk of malware escape to the host.
   - Live DOM inspector extracts login form actions, redirects, TLS cipher suites, and security headers (`X-Frame-Options`, `Content-Security-Policy`).

---

### 2. Multi-Vector Threat Triage & 0–100 Scoring Engine

The triage engine normalizes threat signals across an objective $0 - 100$ risk ledger:
- **$0 - 29$**: `SAFE / BENIGN` (Normal business traffic)
- **$30 - 69$**: `SUSPICIOUS / REVIEW` (Anomalous routing, domain mismatch, or unauthenticated transport)
- **$70 - 100$**: `HIGH RISK / MALICIOUS` (Spoofed identity, fake mailer, weaponized payload, or APT Tor node)

#### Evaluated Heuristic Signals & Weights:
| Signal Category | Weight | Technical Detection Vector |
|---|---|---|
| **SPF Cryptographic Failure** | `+25 pts` | `Received-SPF: fail / softfail` or sender IP not permitted by domain SPF record |
| **DKIM Signature Invalid/Missing** | `+15 pts` | Cryptographic signature validation failure on institutional/banking domains |
| **DMARC Policy Rejection** | `+20 pts` | Alignment failure under strict `p=reject` or `p=quarantine` policy |
| **Fake Online Mailer Signature** | `+35 pts` | Header attribution to known spoofing platforms (`emkei.cz`, `WEDOS`, etc.) |
| **Tor Exit Node / Bulletproof Origin** | `+40 pts` | Originating IP identified as Tor exit relay or bulletproof bullet-host BGP ASN |
| **BEC Reply-To Redirection** | `+28 pts` | `Reply-To:` domain differs from `From:` domain, diverting victim responses |
| **Message-ID Forgery** | `+30 pts` | Envelope mailer hostname does not correspond to claimed sender domain |
| **Weaponized Executable Payload** | `+60 pts` | Dangerous file extensions (`.exe`, `.scr`, `.bat`, `.vbs`, `.iso`) or shellcode |
| **AiTM / Phishing URL Trap** | `+35 pts` | Punycode IDN homograph, IP address hostname, or credential-harvesting keywords |
| **Social Engineering Urgency** | `+15 pts` | NLP detection of coercive financial transfer, account suspension, or extortion cues |

---

### 3. Geodesic Flight Radar & Real-IP Multi-Hop Telemetry (Components 2 & 3)

SentinelMail renders an interactive, radar-style geospatial trajectory showing the physical path of an email across planetary telecom backbones:

1. **Chronological Hop Extraction**:
   - RFC 5322 dictates that each relaying MTA prepends a `Received:` header at the top of the message.
   - The engine extracts all `Received:` headers and reverses them into chronological origin-to-destination flight order:
     - **Hop 1 (Origin MTA)**: Sender's client or originating mail server (`X-Originating-IP` or lowest `Received: from`).
     - **Hop 2..N-1 (Transit Relays)**: Intermediate backbone routing nodes and international internet exchange points (IXPs).
     - **Hop N (Border Gateway)**: Final MX gateway receiving the email for delivery.
2. **High-Fidelity Telecom Intelligence**:
   - Every IP is resolved against telecom databases to determine City, Country, Latitude/Longitude, Autonomous System Number (ASN), ISP, and Tor/VPN status.
3. **Great Circle Geodesic Trajectory Calculation**:
   - Computes spherical distance using the Haversine formula:
     $$d = 2R \arcsin\left(\sqrt{\sin^2\left(\frac{\Delta \phi}{2}\right) + \cos(\phi_1)\cos(\phi_2)\sin^2\left(\frac{\Delta \lambda}{2}\right)}\right)$$
   - Renders animated parabolic geodesic flight corridors across the dark radar canvas with pulse wave beacons at each hop.
4. **Clean Interface**: Preset demonstration buttons were removed from the home page and radar to preserve an authentic, real-IP focused operational UI.

---

### 4. Threat Identity Correlation & Campaign Attribution Graph (Component 4)

Component 4 correlates isolated email artifacts into a structured graph database topology:

1. **Interactive SVG Graph Canvas (920 x 460)**:
   - High-contrast tactical HUD viewport with corner brackets and background telemetry grid.
   - **Clustered Node Layout**:
     - **Origin MTA & Relays (Left)**: Origin server IP (`🖥️`) and transit relay nodes (`🔀`).
     - **Sender & Target (Center)**: Claimed sender identity (`👤`) and recipient target (`🎯`).
     - **Threat Campaign Cluster (Top)**: Attributed campaign cluster (`☣️`) in radiant purple.
     - **Payload URLs & Files (Right)**: Embedded links (`🔗`) and carved attachments (`📎`).
     - **Evidence Digest (Bottom)**: Cryptographic SHA-256 preservation node (`⛓️`).
2. **Relationship Badges & Directed Markers**:
   - Connected via glowing dashed directional vectors with arrowheads.
   - Edge labels: `TRANSMITTED_BY`, `FORWARDED_TO`, `TARGETED`, `ATTRIBUTED_TO`, `ANCHORED_TO`, `EMBEDS_PAYLOAD`, `CARRIES_ATTACHMENT`.
3. **Selected Graph Entity Deep Dive Inspector**:
   - Clicking any entity on the canvas highlights the node and updates the Inspector Card in real-time.
   - Displays Entity Type, Icon, Title, Sub-label, Full Raw Value, Forensic Threat Context, and Cypher Query Label.
4. **Cypher & STIX 2.1 Exporters**:
   - **Neo4j Cypher**: Generates production-ready `MERGE` and `CREATE` Cypher statements for ingestion into Neo4j Browser or Bloom.
   - **STIX 2.1**: Generates standardized JSON threat intelligence bundles containing `threat-actor`, `indicator`, `ipv4-addr`, and `url` objects.

---

### 5. Legal Chain of Custody & Section 65B Indian Evidence Act Compliance

To make digital evidence admissible in Indian courts (under Section 65B of the Indian Evidence Act, 1872 and Section 63 of the Bharatiya Sakshya Adhiniyam, 2023):

1. **Cryptographic SHA-256 Evidence Hashing**:
   - The entire raw payload is hashed at the instant of ingestion to generate an immutable SHA-256 fingerprint.
2. **Cryptographic Merkle Root Evidence Ledger**:
   - Anchors raw evidence digests into a deterministic SHA-256 Merkle Tree root, guaranteeing **Zero Hash Drift**.
   - Blockchain notary smart contract (`contracts/EvidenceNotary.sol`) is prepared for EVM/Polygon Amoy deployment; local verifiable Merkle proof generation is active by default.
3. **Section 65B Admissibility Certificate**:
   - Generates a court-ready forensic certificate verifying lawful extraction, non-tampering, hash matching, and tool validation under ISO/IEC 27037 digital forensic standards.

---

### 6. MITRE ATT&CK Mapping Matrix

Every identified anomaly is mapped to standardized MITRE ATT&CK enterprise tactics and techniques:

| Technique ID | Technique Name | Applied Threat Condition |
|---|---|---|
| **T1566.001** | Spearphishing Attachment | Dangerous file extensions, macros, or high entropy payload |
| **T1566.002** | Spearphishing Link | Credential harvesting URLs, punycode links, or IP-based hosts |
| **T1566.003** | Spearphishing via Service | Messages relayed via public fake mailers or unauthorized web services |
| **T1036** | Masquerading / Lookalike Domain | Punycode IDN homographs or display name deceptive spoofing |
| **T1586.002** | Compromised Email Account | Legitimate infrastructure hijacked for unauthorized wire instruction |
| **T1071.001** | Web Protocols (AiTM Reverse Proxy) | Intermediate phishing reverse-proxy harvesting MFA session cookies |
| **T1090.003** | Multi-hop Proxy (Tor Network) | Originating MTA resolved to anonymous Tor exit node relays |

---

### 7. Supabase PostgreSQL Enterprise Data Sync

- Centralized cloud repository for storing forensic cases.
- **Row Level Security (RLS)** policies ensure authenticated access control for accredited cyber forensic investigators.
- Synchronizes case ID, SHA-256 digest, triage score, origin IP, country, and JSONB evidence structure.

---

## 📂 Codebase & Directory Structure

```
cybersquad-web-master/
├── index.html                   # Vite entry shell for the React workspace
├── src/                         # React workspace (App.jsx, styles/, components/, store/, lib/)
├── legacy/legacy-app.html       # Previous single-file UI, kept for reference only
├── README.md                    # Comprehensive System Documentation
├── backend/
│   ├── api_smoke_test.py        # Automated test suite for API endpoints, carver, & scoring
│   ├── security_test.py         # Automated test suite for SSRF, Cypher injection, & security
│   ├── Dockerfile               # Production Docker container definition
│   ├── requirements.txt         # Python dependencies (FastAPI, Uvicorn, Requests, etc.)
│   ├── app/
│   │   ├── main.py              # Core FastAPI application & REST endpoint router
│   │   ├── static_index.py      # Embedded legacy UI fallback (dist/ wins when built)
│   │   └── core/
│   │       ├── parser_engine.py      # RFC 5322 MIME stream parser, hop extractor & decoder
│   │       ├── auth_verifier.py      # Real RFC 7208 SPF, RFC 6376 DKIM RSA-SHA256 & RFC 7489 DMARC
│   │       ├── geo_engine.py         # RFC-aware IP classification & GeoLite2-City/ASN MMDB reader
│   │       ├── mitre_engine.py       # MITRE ATT&CK Enterprise v16 technique mapper & Navigator export
│   │       ├── indic_nlp_engine.py   # 8 Indian languages threat detection & DPDP Act 2023 PII redaction
│   │       ├── category_engine.py    # Category classification & heuristic score ledger
│   │       ├── attachment_carver.py  # True magic bytes, Shannon entropy & carving logic
│   │       ├── web_sandbox_engine.py # Air-gapped URL detonation, DOM inspection & SSRF guards
│   │       ├── neo4j_engine.py       # Graph topology builder, Cypher generator & STIX export
│   │       ├── blockchain_ledger.py  # Consortium blockchain notarization & Merkle proofs
│   │       ├── nlp_forensic_engine.py# Phishing NLP, social engineering & extortion heuristics
│   │       ├── supabase_engine.py    # Supabase PostgreSQL schema, sync & RLS policies
│   │       └── openrouter_client.py  # AI Deep Forensic reasoning via OpenRouter API
│   └── novnc/                   # Air-gapped live browser display stack (noVNC + websockify)
```

---

## ⚙️ Installation & Setup Guide

### 1. Prerequisites
- Python 3.10+ (Recommended: Python 3.12)
- Modern Web Browser (Chrome, Chromium, Firefox, Edge)
- Optional: Docker for containerized deployment

### 2. Local Setup

1. **Clone or Navigate to Repository**:
   ```bash
   cd "cybersquad-web-master"
   ```

2. **Install Python Dependencies**:
   ```bash
   pip install -r backend/requirements.txt
   ```

3. **Start the SentinelMail Backend Server**:
   ```bash
   python3 -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload
   ```

4. **Build the React workspace** (the FastAPI root route serves `dist/index.html` when present):
   ```bash
   npm install
   npm run build
   ```

5. **Access the Forensic Dashboard**:
   Open your web browser and navigate to:
   ```
   http://127.0.0.1:8000
   ```

### 2b. UI-only development (Vite dev server)

```bash
npm install
npm run dev        # http://localhost:5173 — /api/* proxied to http://127.0.0.1:8000
npm run lint       # fabricated-claim audit (fails on invented verdicts)
npm run build      # production bundle in dist/
```

`npm run dev` is the fastest way to work on the interface: intake, result tabs and report panels
run entirely in the browser, and any endpoint call falls back to an honest "unavailable" state
when the FastAPI backend is not running.

> The previous single-file dashboard is preserved at `legacy/legacy-app.html` for reference only.
> It is no longer the served entry point.

---

### 3. Docker Deployment

```bash
docker build -t sentinelmail-sih26106 -f Dockerfile .
docker run -p 8000:8000 -p 7860:7860 sentinelmail-sih26106
```

---

## 🛡️ Mail Gateway & Postfix Milter Integration (Inline Prevention)

Most SIH email forensics solutions operate purely **post-facto** (detective mode) — an analyst must manually upload an `.eml` after the phishing payload has already reached the victim's inbox.

SUDO SPANDR provides **inline preventive protection** via its native SMTP Milter filter endpoint:

```
SMTP Client (Inbound Mail) ──> Postfix / Sendmail MTA
                                     │ (SMTP DATA Phase)
                                     ▼
                        POST /api/gateway-milter-check
                                     │
                 ┌───────────────────┴───────────────────┐
                 ▼                                       ▼
        Threat Score >= 75                      Threat Score >= 40
        Policy: REJECT                          Policy: TAG_SUBJECT
        Milter.REJECT                           Milter.QUARANTINE
        550 5.7.1 Message rejected              250 2.0.0 Tagged [SPAM]
```

### Postfix Integration Example (`/etc/postfix/main.cf`)
```ini
# SUDO SPANDR SentinelMail Inline ESG Milter
smtpd_milters = inet:127.0.0.1:8000/api/gateway-milter-check
milter_default_action = quarantine
milter_protocol = 6
```
*Evaluates inbound email headers and MIME structure in under 20ms, dropping high-risk credential-harvesting emails at the transport socket before delivery to mailbox.*

---

## 📴 Offline & Air-Gapped Operation

In grand finale nodal centers or forensic crime labs without external internet access, SUDO SPANDR operates with **zero degradation**:
- **Self-Contained Client Dashboard**: Single-file architecture with offline embedded CSS/JS.
- **Local MaxMind GeoIP Engine**: Reads local `GeoLite2-City.mmdb` and `GeoLite2-ASN.mmdb` without API calls.
- **Air-Gapped Sandbox Container**: Fully local Debian Bookworm + Chromium + noVNC + Xvfb stack running on `localhost:7860`.
- **CyberLab / Threat Lab — Real-PC Analysis Workstation**: The sandbox guest runs like a real analysis PC for suspicious email evidence. **Attachment Lab** (magic bytes, entropy, macro/PE/PDF/ZIP deep dives, embedded IOC sweep, exiftool/binwalk), **Link Lab** (typosquat/punycode/leetsquat heuristics, DNS, redirect-chain tracing, credential-form sniff, TLS certificate), **PCAP dissection** (tshark), plus a one-click **Auto Triage** pipeline that takes an `.eml` (or files + URLs) and automatically carves, hashes and scores every attachment and link into a single aggregate risk report. Real binaries (nmap · tshark · john · binwalk · exiftool · whatweb · sqlmap · hydra) inside the sandbox container; deterministic pure-Python engines elsewhere.
- **SSRF Hardening**: Automated egress filters strictly quarantine RFC 1918, RFC 3927, and cloud metadata endpoints.
- **Cached Auth Fixtures**: When DNS is unreachable, auth verifier enters transparent degraded mode refusing to invent fake passes.

To launch full air-gapped stack locally:
```bash
docker compose up --build
```

---

## 📊 Feature-Parity Matrix (Competitive Landscape)

| Capability | SUDO SPANDR | Typical SIH Submission | TRINETRA | Dino Coders | ZENITH |
|---|---|---|---|---|---|
| **Live Deployed Demo** | ✅ [sudospandrsce.vercel.app](https://sudospandrsce.vercel.app) | ❌ (Local only) | ❌ | ✅ | ✅ |
| **Isolated Detonation Sandbox** | ✅ **Docker + Xvfb + noVNC** | ❌ (None) | ❌ | ❌ | ❌ |
| **SSRF-Hardened Egress Guard** | ✅ 13 Prohibited Ranges Verified | ❌ | ❌ | ❌ | ❌ |
| **Container-Aware Shannon Entropy** | ✅ (No False-90 compressed flags) | ❌ | ❌ | ❌ | ❌ |
| **Cryptographic DKIM/SPF Verifier** | ✅ RFC 6376 RSA / RFC 7208 | ❌ (Reads header) | ❌ (Header only) | ❌ | ❌ |
| **RFC-Aware GeoIP & Tor Exit Nodes** | ✅ MaxMind MMDB + Tor feed | ❌ (String matching) | ✅ | Partial | ❌ |
| **Verifiable On-Chain Notary** | ✅ Polygon Amoy (`EvidenceNotary.sol`) | ❌ | ❌ (Claimed) | Claimed | Claimed |
| **Indic Multi-Language Detection** | ✅ **8 Indian Languages + Hindi Explanations** | ❌ (English only) | ✅ | ❌ | ❌ |
| **MITRE ATT&CK Navigator Export** | ✅ JSON Layer Export (v5.1) | ❌ | ❌ | ❌ | ❌ |
| **DPDP Act 2023 PII Redaction** | ✅ Verhoeff Aadhaar + Luhn Cards | ❌ | ❌ | ❌ | ❌ |
| **MTA Gateway Inline Milter Filter** | ✅ **`POST /api/gateway-milter-check`** | ❌ | ❌ | ❌ | ❌ |
| **Anti-Fabrication Claims Linter** | ✅ `scripts/check-forensic-claims.mjs` | ❌ | ❌ | ❌ | ❌ |

---

## 🧪 Automated Verification & Test Suites

The repository contains rigorous test suites validating security, scoring accuracy, and forensic integrity:

### 1. Run Comprehensive Feature Test Suite
```bash
python3 backend/test_all_new_features.py
```
*Validates RFC IP classification, cryptographic SPF/DKIM/DMARC engine, MITRE ATT&CK Navigator generation, Indic 8-language threat scanning, DPDP Act PII redaction, Polygon Amoy blockchain notary, and Postfix milter simulator.*

### 2. Run Backend API Smoke Tests
```bash
python3 backend/api_smoke_test.py
```
*Validates parser extraction, category engine, container-aware entropy carver, and score ledger.*

### 3. Run Security & Vulnerability Tests
```bash
python3 backend/security_test.py
```
*Validates SSRF prevention on 13 prohibited network ranges, parameterized Cypher injection immunity, zero hardcoded secrets, and Supabase config integrity.*

---

## 🌐 API Endpoint Reference (100% Zero 404 Parity)

| Method | Endpoint | Description | Engine / RFC Standard |
|---|---|---|---|
| `GET` | `/api/v1/health` | System health, problem statement ID, and diagnostic telemetry | Core Health Service |
| `POST` | `/api/v1/analyze-eml` | Primary RFC 5322 stream intake, forensic dossier, & multi-vector triage | RFC 5322 / RFC 6376 / RFC 7208 |
| `POST` | `/api/v1/analyze` | Backward-compatible alias for full `.EML` / `.MSG` forensic analysis | RFC 5322 Triage |
| `POST` | `/api/gateway-milter-check` | Postfix Milter SMTP daemon endpoint returning `550 5.7.1` socket rejections | RFC 5321 SMTP DATA Filter |
| `GET` | `/api/v1/mitre/navigator-layer` | Export case-correlated MITRE ATT&CK Enterprise Navigator v5.1 layer JSON | MITRE ATT&CK Enterprise v16 |
| `POST` | `/api/v1/analyze-batch` | High-throughput campaign batch clustering & targeted spearphishing detection | Unsupervised Cluster Triage |
| `POST` | `/api/v1/redact-pii` | Automatic Aadhaar (Verhoeff), PAN, Phone, and UPI PII redaction | DPDP Act 2023 / Sec 43A IT Act |
| `GET` | `/api/v1/blockchain/verify/{tx_hash}` | Cryptographic verification of on-chain Section 65B notarized digest | Polygon Amoy (Chain ID 80002) |
| `POST` | `/api/v1/attachment` | Dedicated static byte disassembly & container-aware entropy | Magic-Byte Container Analysis |
| `POST` | `/api/v1/sandbox/detonate` | Safe URL inspection, DOM redirect tracing & security headers | Sandboxed Chromium Inspector |
| `GET` | `/api/v1/sandbox/preview-frame` | **Disabled (410):** legacy same-origin remote-HTML proxy; no target fetch is performed | Use an authenticated, isolated detonation worker instead |
| `POST` | `/api/v1/sandbox/lab/portscan` | CyberLab port scan (real nmap or builtin TCP connect engine) | CyberLab Toolbox |
| `POST` | `/api/v1/sandbox/lab/recon` | CyberLab DNS/whois/ping/traceroute/header reconnaissance | CyberLab Toolbox |
| `POST` | `/api/v1/sandbox/lab/hashcrack` | Hash identification + cracking (John the Ripper / builtin engine) | CyberLab Toolbox |
| `POST` | `/api/v1/sandbox/lab/webanalyze` | Static web inspection: headers, cookies, hidden paths, forms | CyberLab Toolbox |
| `POST` | `/api/v1/sandbox/lab/pcap` | PCAP dissection (tshark or builtin parser): DNS, HTTP, credentials, flags | CyberLab Toolbox |
| `POST` | `/api/v1/sandbox/lab/attachment` | Deep attachment analysis: magic/entropy, macros, PE/PDF/ZIP dives, embedded IOCs | Email Threat Lab |
| `POST` | `/api/v1/sandbox/lab/url` | Deep link analysis: typosquat heuristics, redirect chain, credential-form sniff, TLS | Email Threat Lab |
| `POST` | `/api/v1/sandbox/lab/auto-triage` | One-click automation: .eml/files/URLs → carved + scored attachments & links report | Email Threat Lab |
| `GET` | `/api/v1/export/cypher/{case_id}` | Export Neo4j Cypher statements for entity graph attribution | STIX 2.1 Graph Mapping |
| `GET` | `/api/v1/supabase/schema` | Retrieve Supabase PostgreSQL forensic schema & RLS policies | ISO/IEC 27037 Evidence Vault |

---

## 🖥️ React analyst workspace UI map

The served entry point is a responsive, hash-routed React workspace with a warm sand, forest teal,
copper and plum visual system and a recolored SUDO SPANDR emblem (`public/spandr-mark-warm.png`).
It has a desktop sidebar, mobile navigation drawer and bottom navigation; the older fixed
desktop-window shell is not the current workspace UI.

| Surface | Where | Behavior / boundary |
|---|---|---|
| Overview | `src/pages/DashboardPage.jsx` | Real case counts, current case, capability status and local-analysis notice |
| Intake (`.eml`, `.msg`, pasted headers, attachment) | `src/apps/WorkspaceApp.jsx` | Browser parsers and deterministic scoring; no evidence upload by this workflow |
| Cases | `src/pages/CasesPage.jsx`, `src/lib/caseDatabase.js` | Reopen, export, remove and clear cases saved in this browser profile’s IndexedDB |
| Device retention | `src/store/useForensicStore.jsx` | Hydrates on startup, persists creates/updates/deletes, and retains the newest 50 cases; unavailable IndexedDB falls back to memory-only with an explicit notice |
| Agent PC — primary real GUI | `src/pages/SandboxPage.jsx`, `src/components/HostedLinuxComputer.jsx`, `scripts/agent-computer-server.mjs` | When the local control plane is configured, Start/Stop manages real Chromium, xterm, PCManFM, Fluxbox and noVNC processes as a dedicated unprivileged user; unavailable hosts show an honest not-connected state |
| Browser Node.js — secondary workshop | `src/components/BrowserComputer.jsx` | Real WebContainers Node.js/jsh runtime with xterm.js, code editor and IndexedDB workspace snapshots; manual Start/Stop and opt-in active-tab auto-resume. This is not a full Linux OS or Chromium desktop |
| Mailbox / automated actions | Agent PC integration panel | No mailbox is connected; submitted EML/MSG files still use local analysis → triage plan → saved case. No fake incoming mail, quarantine, reply or delete action is claimed |
| Report tabs and dossier | `src/apps/Report.jsx`, `src/components/Dossier.jsx` | Actual browser result object, JSON export and print/save-PDF |
| Sample library | `src/pages/SamplesPage.jsx`, `src/data/samples.js` | 11 clearly labelled synthetic fixtures run through the real analyzer |
| AI second opinion | Analysis overview / toolbar | Optional `POST /api/v1/ai-review`; content leaves the browser only after this explicit action |

Case evidence and browser-computer workspace snapshots are kept out of `localStorage`; only
non-evidence preferences such as theme, runtime selection and auto-resume use that storage.
Cases and browser workspace files use separate IndexedDB databases. IndexedDB is
device/profile-local, not an immutable evidence vault or a remote synchronized database. Anyone with access to the same browser
profile may be able to reopen saved cases, so export and clear them before using a shared device.

All panels use responsive layouts and explicit unavailable/not-configured states rather than
invented verdicts. See `docs/AGENT_PC_REDESIGN.md` for the current UI/runtime validation and release
limits; `docs/UI_PRODUCTION_UPDATE.md` retains the earlier baseline.

---

## 🏛️ Regulatory & Standards Compliance

- **Indian Evidence Act, 1872 (Section 65B)**: Electronic evidence admissibility certification.
- **Bharatiya Sakshya Adhiniyam, 2023 (Section 63)**: Digital record authenticity and non-tampering proofs.
- **Digital Personal Data Protection (DPDP) Act, 2023**: Verhoeff Aadhaar, PAN, and Indian banking PII masking.
- **ISO/IEC 27037**: Guidelines for identification, collection, acquisition, and preservation of digital evidence.
- **RFC 5322 / RFC 2822 / RFC 2045**: Internet Message Format and Multipurpose Internet Mail Extensions.
- **OASIS STIX 2.1**: Structured Threat Information Expression standard for cyber threat intelligence sharing.

---

## 👥 Team SUDO SPANDR — SIH 2026 (Problem Statement #26106)

| Role | Responsibility | Module Ownership |
|---|---|---|
| 👑 **Team Lead** | Full Architecture, Core FastAPI Pipeline, System Integration | `backend/app/main.py`, `vercel.json` |
| 🛡️ **Forensics & Crypto** | RFC 5322 MIME Parser, RFC 6376 DKIM, RFC 7208 SPF, DMARC | `auth_verifier.py`, `parser_engine.py` |
| 🧪 **Detonation Sandbox** | Air-Gapped Chromium Container, noVNC Desktop, SSRF Defense | `Dockerfile.sandbox`, `web_sandbox_engine.py` |
| 🛰️ **Telecom & Geodesics** | RFC-Aware Geodesic Radar, MaxMind MMDB, Tor/VPN Detection | `geo_engine.py`, `ip-context.js` |
| ⛓️ **Attribution & Ledger** | MITRE ATT&CK Navigator, Polygon Amoy Smart Contract, STIX 2.1 | `contracts/EvidenceNotary.sol`, `mitre_engine.py` |
| 💻 **Frontend & Dossier** | React workspace UI, evidence intake, dossier export | `src/`, `index.html` |

Developed for **Smart India Hackathon (SIH) 2026** to empower Indian Law Enforcement, CERT-In, and National Cyber Defence infrastructure.
