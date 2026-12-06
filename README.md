# VaniKhata (वाणी-खाता)

Real-time, voice-first AI counter assistant & B2B enterprise control tower for Indian kirana stores (**Sharma Kirana Store**), built with **Vertex AI Gemini Multimodal Live API** (`google-genai`), **Google ADK (`google-adk`)**, **Google Cloud Model Armor**, **Cloud Firestore**, and **FastAPI + WebSockets** on **Google Cloud Run**.

## Key Features
- **Native Audio-to-Audio Streaming (16kHz PCM in / 24kHz PCM out):** Sub-second Hindi, Marwari/Rajasthani, and Hinglish voice interaction with **mid-sentence barge-in / interruption** and instant text/voice auto-connect.
- **Google ADK Multi-Agent Architecture (`app/agents/adk_agents.py`):** `vanikhata_root_dispatcher` (`LlmAgent`) routing in-process to `ledger_sub_agent`, `restock_sub_agent`, and `credit_sub_agent` via `FunctionTool`s with zero extra latency.
- **Google Cloud Model Armor (`app/security.py`):** Inline AI firewall screening user prompts and voice transcriptions for prompt injection / jailbreaks before tool execution.
- **Cloud Firestore + Local SQLite (`app/firestore_store.py`, `app/db.py`):** Persistent Firestore collections (`khata_ledger`, `inventory_skus`, `erp_purchase_orders`, `nbfc_credit_profile`, `chat_history`) with parallel batch reset (`↺ Reset Demo`).
- **Live Telemetry Badges (`app/telemetry.py`):** Real-time **Response Latency (`ms` + Session Avg)** and **Per-Transaction Cost (`< ₹0.15 / tx` + live USD→INR FX & Session Total)** with hover calculation breakdowns.
- **4-Tab B2B Control Tower:**
  1. **Live Khata:** Digital *udhaar*/cash/repayment ledger, phonetic customer matching, multi-turn draft slot memory, and itemized **Retail Bill Calculator** (`kilo`, `pao`, `peti`).
  2. **Available Inventory:** 15-SKU kirana catalog with Wholesale & Retail pricing, red low-stock highlights, and voice-driven SKU creation (`add_inventory_sku`).
  3. **Distributor ERP Orders + Manual HITL Gate:** Orders **> ₹2,000** or healthy-stock orders pause mic streaming and open a multi-item checkbox modal; manual confirmation logs a timestamped **Manual HITL Audit** card in chat and queues JSON to `QUEUED_TO_ERP`.
  4. **NBFC Micro-Credit:** Evaluates verified cashflows & repayment discipline against NBFC underwriting rules (`Policy §1.1–§4.1`) with auditable citations.
- **Daily WhatsApp Summary:** Spoken command *"Aaj ke hisab ka WhatsApp summary bana do"* generates a shareable daily shop summary card.

## Local Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# Edit .env: set GOOGLE_GENAI_USE_VERTEXAI=true, GOOGLE_CLOUD_PROJECT, USE_FIRESTORE=true (or false for SQLite),
# and optional MODEL_ARMOR_TEMPLATE

uvicorn app.main:app --reload --port 8080
```

Open `http://localhost:8080` in Chrome.

## Running Automated Tests

```bash
pytest -v
```

## Google Cloud Run Deployment (Vertex AI + Firestore + Model Armor)

```bash
gcloud config set project YOUR_GCP_PROJECT_ID

gcloud run deploy vanikhata \
  --source . \
  --region us-central1 \
  --allow-unauthenticated \
  --set-env-vars "GOOGLE_GENAI_USE_VERTEXAI=true,GOOGLE_CLOUD_PROJECT=YOUR_GCP_PROJECT_ID,GOOGLE_CLOUD_LOCATION=us-central1,GEMINI_LIVE_MODEL=gemini-live-2.5-flash-native-audio,USE_FIRESTORE=true,MODEL_ARMOR_TEMPLATE=projects/YOUR_GCP_PROJECT_ID/locations/us-central1/templates/vanikhata-guard" \
  --session-affinity \
  --timeout 3600 \
  --max-instances 1
```

*(Ensure the Cloud Run service account has **Vertex AI User** `roles/aiplatform.user`, **Cloud Datastore User** `roles/datastore.user`, and **Model Armor User** `roles/modelarmor.user` IAM roles.)*
