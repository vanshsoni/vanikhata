# VaniKhata (वाणी-खाता)

Real-time, voice-first AI counter assistant & B2B enterprise control tower for Indian kirana stores (**Sharma Kirana Store**), built with **Gemini Multimodal Live API** (`google-genai`), **FastAPI + WebSockets**, and a multi-agent tool architecture.

## Key Features
- **Native Audio-to-Audio Streaming (16kHz PCM in / 24kHz PCM out):** Sub-second Hindi, Marwari/Rajasthani, and Hinglish voice interaction with **mid-sentence barge-in / interruption**.
- **Live Telemetry Badges:** Real-time **Response Latency (`ms` + Session Avg)** and **Per-Transaction Cost (`< ₹0.15 / tx` + live USD→INR FX & Session Total)** with hover breakdowns.
- **Live Khata & Multi-Turn Draft Memory:** Updates digital *udhaar* / cash / repayment ledgers, handles phonetic customer matching (*"Bhavani vs Bhawani"*), calculates itemized retail bills (`calculate_retail_bill` with `kilo`, `pao`, `peti`), and preserves multi-turn draft slots across turns.
- **Available Inventory (15 SKUs):** Pre-seeded kirana catalog with Wholesale & Retail pricing, low-stock red highlights, and voice-driven new SKU creation (`add_inventory_sku`) + stock updates.
- **Distributor ERP Orders + Manual HITL Gate:** Orders **> ₹2,000** or healthy-stock orders pause in `PENDING_APPROVAL` with mic auto-paused and a multi-item checkbox modal; manual confirmation logs a timestamped **Manual HITL Audit** card in chat and queues JSON to `QUEUED_TO_ERP`.
- **NBFC Micro-Credit (Grounded RAG):** Evaluates actual verified cashflows & repayment discipline against NBFC policy rules (`Policy §1.1`, `§2.1`, `§3.2`, `§4.1`) with auditable citations.
- **Daily WhatsApp Summary:** Spoken command *"Aaj ke hisab ka WhatsApp summary bana do"* generates a shareable daily shop summary card.

## Local Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# Edit .env: set either GEMINI_API_KEY (AI Studio) OR GOOGLE_GENAI_USE_VERTEXAI=true + GOOGLE_CLOUD_PROJECT

uvicorn app.main:app --reload --port 8080
```

Open `http://localhost:8080` in Chrome.

## Running Automated Tests

```bash
pytest -v
```

## Google Cloud Run Deployment (Vertex AI)

```bash
gcloud config set project YOUR_GCP_PROJECT_ID

gcloud run deploy vanikhata \
  --source . \
  --region us-central1 \
  --allow-unauthenticated \
  --set-env-vars "GOOGLE_GENAI_USE_VERTEXAI=true,GOOGLE_CLOUD_PROJECT=YOUR_GCP_PROJECT_ID,GOOGLE_CLOUD_LOCATION=us-central1,GEMINI_LIVE_MODEL=gemini-live-2.5-flash-native-audio,DB_PATH=/tmp/vanikhata.db" \
  --session-affinity \
  --timeout 3600 \
  --max-instances 1
```

*(Ensure the Cloud Run service account has the **Vertex AI User** `roles/aiplatform.user` IAM role.)*
