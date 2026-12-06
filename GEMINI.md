# Project: VaniKhata (वाणी-खाता) — Build with Google Gemini Hackathon Prototype

## 1. Hackathon Context & Deadline
- **Event:** Build with Google Gemini (YourStory + Google Cloud + Hack2skill)
- **Track:** PS 04 — Open Innovation: Real-World Voice AI with Google Gemini
- **Status:** Shortlisted ($100 Google Cloud credits approved)
- **Final Prototype & Demo Video Deadline:** December 6, 2026

## 2. Mandatory Reviewer Feedback & Demo Requirements
Every feature built MUST satisfy both the PS 04 rubric and the shortlist reviewers' explicit feedback:
1. **Native Audio-to-Audio Streaming (Gemini Multimodal Live API):** Use real-time WebSocket audio streaming (`google-genai` SDK) for sub-second conversational flow, natural turn-taking, and **mid-sentence barge-in / interruption handling** (e.g., user interrupts mid-response: *"Ruko, Ramesh nahi, Suresh ke khate mein likho"* and the agent immediately stops speaking and updates the ledger).
2. **Vernacular & Noisy-Counter Resilience:** Support code-switched **Hindi, Marwari/Rajasthani, and Hinglish**, including Indian retail units (`kilo`, `pao`, `dabba`, `peti`), under realistic background shop noise.
3. **Visible Telemetry Badges in UI (Mandatory for Demo):**
   - **Live Response Latency Badge:** Measure and display exact end-of-speech to first audio/tool response time in milliseconds (e.g., `Response Latency: 410 ms`).
   - **Live Per-Transaction Cost Estimator:** Display amortized token + context-caching cost per turn proving `< ₹0.15 / transaction` via Vertex AI Context Caching.
4. **End-to-End Action Execution (Not Passive Q&A):**
   - **Ledger Sub-Agent:** Updates digital *udhaar* / cash ledger and triggers a simulated **WhatsApp Business API** customer receipt log.
   - **Restock Sub-Agent + HITL Gate:** Checks inventory thresholds against a context-cached FMCG distributor SKU catalog. Any replenishment Purchase Order **> ₹2,000** MUST pause in `PENDING_APPROVAL` and ask for voice/tap confirmation (*"₹3,000 ka Parle-G order ready hai — confirm karein?"*) before committing JSON to the **Distributor ERP Queue**.
   - **Credit Sub-Agent (Grounded RAG):** Evaluates verified daily cash flows against NBFC micro-loan underwriting rules to display an auditable working-capital eligibility score with policy citations.
5. **Bonus Feature:** Support spoken command *"Aaj ke hisab ka WhatsApp summary bana do"* to generate a shareable daily shop summary card.

## 3. Target Architecture & Tech Stack
- **Backend:** Python 3.11+, FastAPI + WebSockets (`uvicorn`), `google-genai` SDK (Gemini Live API / Gemini Flash), structured around Google Agent Development Kit (ADK) multi-agent pattern (Root Dispatcher + Ledger, Restock, Credit sub-agents).
- **Database:** Local SQLite or structured JSON store mirroring Cloud Firestore collections (`khata_ledger`, `inventory_skus`, `erp_purchase_orders`, `nbfc_credit_profile`) pre-seeded with realistic Indian kirana data (customers: Ramesh, Suresh; SKUs: Chini/Sugar, Mustard Oil, Parle-G Biscuit) so it runs immediately locally and deploys cleanly to **Google Cloud Run**.
- **Frontend (No Native Mobile Build Required):** Responsive Split-Screen Web App (`static/index.html`, `static/app.js`, Tailwind CSS, Web Audio API 16kHz PCM capture + 24kHz playback):
  - **Left Panel (Mobile Phone Frame — "Sharma Kirana Store, Udaipur"):** Oversized "Start Live Voice Counter" mic toggle, live audio waveform, real-time bilingual transcript, spoken confirmation read-back, and HITL Confirm/Cancel modal for orders > ₹2,000.
  - **Right Panel (Enterprise B2B Control Tower):** Live Latency & `< ₹0.15/tx` Cost Telemetry header + 3 tabs (**Live Khata & WhatsApp Receipts**, **FMCG Distributor ERP Order Queue**, **NBFC Micro-Credit Underwriting**).
- **Deployment Deliverables:** Include `requirements.txt`, `Dockerfile`, `.env.example`, and `README.md` with exact `gcloud run deploy` commands.

## 4. Engineering Rules
- Never hardcode API keys; read `GEMINI_API_KEY` or Vertex AI project config from `.env`.
- Keep all UI labels clean and demo-ready so the split-screen interface works cleanly in a 90-second unscripted screen recording.