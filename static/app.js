const micToggleBtn = document.getElementById("micToggleBtn");
const micIcon = document.getElementById("micIcon");
const voiceWaveBar = document.getElementById("voiceWaveBar");
const sendTextBtn = document.getElementById("sendTextBtn");
const bargeInBadge = document.getElementById("bargeInBadge");
const transcriptFeed = document.getElementById("transcriptFeed");
const waveformCanvas = document.getElementById("waveformCanvas");
const waveCtx = waveformCanvas.getContext("2d");

const latencyValue = document.getElementById("latencyValue");
const costValue = document.getElementById("costValue");
const resetDemoBtn = document.getElementById("resetDemoBtn");
const summaryQuickBtn = document.getElementById("summaryQuickBtn");

const hitlModal = document.getElementById("hitlModal");
const hitlDesc = document.getElementById("hitlDesc");
const hitlConfirmBtn = document.getElementById("hitlConfirmBtn");
const hitlCancelBtn = document.getElementById("hitlCancelBtn");

const summaryModal = document.getElementById("summaryModal");
const summaryText = document.getElementById("summaryText");
const closeSummaryBtn = document.getElementById("closeSummaryBtn");
const copySummaryBtn = document.getElementById("copySummaryBtn");

const textCommandForm = document.getElementById("textCommandForm");
const textCommandInput = document.getElementById("textCommandInput");

let ws = null;
let isLive = false;
let captureCtx = null;
let playbackCtx = null;
let micStream = null;
let workletNode = null;
let activeSources = [];
let nextPlayTime = 0;
let pendingHitlPoId = null;
let pendingHitlItems = [];
let latestDailySummary = null;
let currentRms = 0;
let isHitlPaused = false;

// --- Tab Switching ---
document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    const target = btn.dataset.tab;
    document.querySelectorAll(".tab-btn").forEach((b) => {
      b.classList.remove("border-blue-600", "text-blue-700", "bg-white", "font-bold");
      b.classList.add("border-transparent", "text-slate-500", "font-semibold");
    });
    btn.classList.add("border-blue-600", "text-blue-700", "bg-white", "font-bold");
    btn.classList.remove("border-transparent", "text-slate-500", "font-semibold");

    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.add("hidden"));
    document.getElementById(`tab-${target}`).classList.remove("hidden");
  });
});

// --- Waveform Animation ---
function drawWaveform() {
  const w = waveformCanvas.width;
  const h = waveformCanvas.height;
  waveCtx.clearRect(0, 0, w, h);

  const bars = 28;
  const barWidth = w / bars - 2;
  for (let i = 0; i < bars; i++) {
    const amp = isLive
      ? Math.max(4, Math.min(h - 4, (currentRms * 180 + Math.random() * 8) * (0.6 + 0.4 * Math.sin(i * 0.6 + Date.now() / 120))))
      : 4;
    waveCtx.fillStyle = isLive ? "#0284c7" : "#cbd5e1";
    const y = (h - amp) / 2;
    waveCtx.fillRect(i * (barWidth + 2), y, barWidth, amp);
  }
  requestAnimationFrame(drawWaveform);
}
drawWaveform();

// --- Transcript Helper ---
let lastRole = null;
let lastBubble = null;
let lastTranscriptTs = 0;

function resetTranscriptBubble() {
  lastRole = null;
  lastBubble = null;
}

function appendAuditCard(auditText) {
  resetTranscriptBubble();
  const timeStr = new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  const card = document.createElement("div");
  card.className = "rounded-xl p-3 text-xs border bg-emerald-50 border-emerald-200 text-emerald-900 shadow-sm animate-fade-slide";
  card.innerHTML = `
    <div class="flex items-center justify-between text-[10px] uppercase tracking-wider font-bold text-emerald-700 mb-1">
      <span>🛡️ Manual HITL Audit</span>
      <span>${timeStr}</span>
    </div>
    <div class="font-medium leading-relaxed">${auditText}</div>
  `;
  transcriptFeed.appendChild(card);
  transcriptFeed.scrollTop = transcriptFeed.scrollHeight;
}
function appendSecurityCard(message) {
  resetTranscriptBubble();
  const card = document.createElement("div");
  card.className = "rounded-xl p-3 text-xs border bg-rose-50 border-rose-200 text-rose-900 shadow-sm animate-fade-slide";
  card.innerHTML = `
    <div class="text-[10px] uppercase tracking-wider font-bold text-rose-700 mb-1">🛡️ Google Cloud Model Armor</div>
    <div class="font-medium leading-relaxed">${message}</div>
  `;
  transcriptFeed.appendChild(card);
  transcriptFeed.scrollTop = transcriptFeed.scrollHeight;
}

function showThinkingIndicator() {
  if (document.getElementById("thinkingBubble")) return;
  const el = document.createElement("div");
  el.id = "thinkingBubble";
  el.className = "rounded-xl p-3 text-xs border bg-white border-sky-100 text-slate-500 mr-6 shadow-sm animate-fade-slide flex items-center gap-2";
  el.innerHTML = `
    <span class="text-[10px] uppercase tracking-wider font-bold text-blue-600">VaniKhata</span>
    <span class="flex items-center gap-1">
      <span class="w-1.5 h-1.5 rounded-full bg-blue-500 animate-bounce" style="animation-delay: 0ms"></span>
      <span class="w-1.5 h-1.5 rounded-full bg-blue-500 animate-bounce" style="animation-delay: 150ms"></span>
      <span class="w-1.5 h-1.5 rounded-full bg-blue-500 animate-bounce" style="animation-delay: 300ms"></span>
    </span>
  `;
  transcriptFeed.appendChild(el);
  transcriptFeed.scrollTop = transcriptFeed.scrollHeight;
}

function hideThinkingIndicator() {
  const el = document.getElementById("thinkingBubble");
  if (el) el.remove();
}

function appendTranscript(role, text) {
  if (!text || !text.trim()) return;
  if (role === "agent") hideThinkingIndicator();
  const now = Date.now();
  if (lastRole === role && lastBubble && now - lastTranscriptTs < 2500) {
    lastBubble.querySelector(".msg-body").textContent += text;
    lastTranscriptTs = now;
    transcriptFeed.scrollTop = transcriptFeed.scrollHeight;
    return;
  }
  lastTranscriptTs = now;

  const wrapper = document.createElement("div");
  const isUser = role === "user";
  wrapper.className = `rounded-xl p-3 text-xs border shadow-sm animate-fade-slide ${
    isUser
      ? "bg-blue-600 border-blue-600 text-white ml-6"
      : "bg-white border-sky-100 text-slate-700 mr-6"
  }`;

  const label = document.createElement("div");
  label.className = `text-[10px] uppercase tracking-wider font-bold mb-1 ${
    isUser ? "text-sky-100" : "text-blue-600"
  }`;
  label.textContent = isUser ? "Shopkeeper (You)" : "VaniKhata";

  const body = document.createElement("div");
  body.className = "msg-body leading-relaxed";
  body.textContent = text;

  wrapper.appendChild(label);
  wrapper.appendChild(body);
  transcriptFeed.appendChild(wrapper);
  transcriptFeed.scrollTop = transcriptFeed.scrollHeight;

  lastRole = role;
  lastBubble = wrapper;
}

// --- Instant Barge-In Audio Flush ---
function flushPlaybackQueue() {
  activeSources.forEach((src) => {
    try {
      src.stop();
    } catch (_) {}
  });
  activeSources = [];
  if (playbackCtx) {
    nextPlayTime = playbackCtx.currentTime;
  }
  bargeInBadge.textContent = "⚡ Interrupted";
  bargeInBadge.classList.remove("hidden");
  setTimeout(() => {
    bargeInBadge.textContent = isLive ? "● Listening" : "";
    if (!isLive) bargeInBadge.classList.add("hidden");
  }, 1500);
}

// --- 24kHz PCM Playback ---
function playPcm24k(arrayBuffer) {
  const usableBytes = arrayBuffer.byteLength - (arrayBuffer.byteLength % 2);
  if (usableBytes < 2) return;

  if (!playbackCtx) {
    playbackCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 24000 });
  }
  if (playbackCtx.state === "suspended") {
    playbackCtx.resume();
  }

  const int16 = new Int16Array(arrayBuffer, 0, usableBytes / 2);
  const float32 = new Float32Array(int16.length);
  for (let i = 0; i < int16.length; i++) {
    float32[i] = int16[i] / 32768.0;
  }

  const audioBuffer = playbackCtx.createBuffer(1, float32.length, 24000);
  audioBuffer.copyToChannel(float32, 0);

  const src = playbackCtx.createBufferSource();
  src.buffer = audioBuffer;
  src.connect(playbackCtx.destination);

  const startAt = Math.max(playbackCtx.currentTime, nextPlayTime);
  src.start(startAt);
  nextPlayTime = startAt + audioBuffer.duration;

  activeSources.push(src);
  src.onended = () => {
    activeSources = activeSources.filter((s) => s !== src);
  };
}

// --- WebSocket & Audio Lifecycle ---
function ensureWebSocket(onOpenCallback) {
  if (ws && ws.readyState === WebSocket.OPEN) {
    if (onOpenCallback) onOpenCallback();
    return;
  }
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws/voice`);
  ws.binaryType = "arraybuffer";

  ws.onopen = () => {
    if (onOpenCallback) onOpenCallback();
  };

  ws.onmessage = (event) => {
    if (event.data instanceof ArrayBuffer) {
      hideThinkingIndicator();
      playPcm24k(event.data);
      return;
    }

    const msg = JSON.parse(event.data);
    if (msg.type === "thinking") {
      showThinkingIndicator();
    } else if (msg.type === "interrupted") {
      hideThinkingIndicator();
      flushPlaybackQueue();
      resetTranscriptBubble();
    } else if (msg.type === "transcript") {
      appendTranscript(msg.role, msg.text);
    } else if (msg.type === "latency") {
      latencyValue.textContent = `${msg.latency_ms} ms`;
    } else if (msg.type === "telemetry" && msg.telemetry) {
      hideThinkingIndicator();
      updateTelemetry(msg.telemetry);
      resetTranscriptBubble();
    } else if (msg.type === "state_update") {
      if (msg.telemetry) updateTelemetry(msg.telemetry);
      if (msg.state) renderState(msg.state);
      resetTranscriptBubble();
    } else if (msg.type === "hitl_prompt" && (msg.items || msg.po)) {
      const incoming = msg.items || [msg.po];
      const merged = [...pendingHitlItems];
      incoming.forEach((item) => {
        if (item && item.po_id && !merged.some((m) => m.po_id === item.po_id)) {
          merged.push(item);
        }
      });
      showHitlModal(merged);
    } else if (msg.type === "hitl_closed") {
      hitlModal.classList.add("hidden");
      pendingHitlPoId = null;
      pendingHitlItems = [];
    } else if (msg.type === "daily_summary" && msg.summary) {
      showSummaryModal(msg.summary);
    } else if (msg.type === "security_blocked") {
      hideThinkingIndicator();
      flushPlaybackQueue();
      appendSecurityCard(msg.message || "Blocked by Google Cloud Model Armor.");
    } else if (msg.type === "error") {
      hideThinkingIndicator();
      appendTranscript("agent", `⚠️ ${msg.message}`);
    }
  };

  ws.onerror = () => {
    hideThinkingIndicator();
    appendTranscript("agent", "⚠️ Connection error — please check if the server is running.");
    stopLiveCounter();
  };

  ws.onclose = () => {
    stopLiveCounter();
  };
}

// --- Start / Stop Live Voice Counter ---
async function startLiveCounter() {
  // Unlock playback AudioContext directly inside user click gesture
  if (!playbackCtx) {
    playbackCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 24000 });
  }
  if (playbackCtx.state === "suspended") {
    await playbackCtx.resume();
  }
  nextPlayTime = playbackCtx.currentTime;

  bargeInBadge.textContent = "● Connecting...";
  bargeInBadge.classList.remove("hidden");

  ensureWebSocket(async () => {
    try {
      micStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          sampleRate: 16000,
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      captureCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 16000 });
      await captureCtx.audioWorklet.addModule("/static/pcm-processor.js");

      const source = captureCtx.createMediaStreamSource(micStream);
      workletNode = new AudioWorkletNode(captureCtx, "pcm-processor");
      workletNode.port.onmessage = (e) => {
        currentRms = isHitlPaused ? 0 : (e.data.rms || 0);
        if (!isHitlPaused && ws && ws.readyState === WebSocket.OPEN) {
          ws.send(e.data.pcm);
        }
      };
      const silentGain = captureCtx.createGain();
      silentGain.gain.value = 0;
      source.connect(workletNode);
      workletNode.connect(silentGain);
      silentGain.connect(captureCtx.destination);

      isLive = true;
      bargeInBadge.textContent = "● Listening";
      bargeInBadge.classList.remove("hidden");
      textCommandInput.classList.add("hidden");
      sendTextBtn.classList.add("hidden");
      voiceWaveBar.classList.remove("hidden");
      micToggleBtn.className = "shrink-0 w-9 h-9 rounded-xl bg-rose-50 hover:bg-rose-100 border border-rose-200 text-rose-600 flex items-center justify-center transition active:scale-95";
      micIcon.innerHTML = `<svg class="w-4 h-4" fill="currentColor" viewBox="0 0 24 24"><rect x="6" y="6" width="12" height="12" rx="2"/></svg>`;
    } catch (err) {
      appendTranscript("agent", `Microphone error: ${err.message}`);
      stopLiveCounter();
    }
  });
}

function stopLiveCounter() {
  isLive = false;
  isHitlPaused = false;
  currentRms = 0;
  flushPlaybackQueue();
  if (workletNode) {
    workletNode.disconnect();
    workletNode = null;
  }
  if (captureCtx) {
    captureCtx.close();
    captureCtx = null;
  }
  if (micStream) {
    micStream.getTracks().forEach((t) => t.stop());
    micStream = null;
  }
  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.close();
  }
  ws = null;

  bargeInBadge.textContent = "";
  bargeInBadge.classList.add("hidden");
  voiceWaveBar.classList.add("hidden");
  textCommandInput.classList.remove("hidden");
  sendTextBtn.classList.remove("hidden");
  micToggleBtn.className = "shrink-0 w-9 h-9 rounded-xl bg-sky-50 hover:bg-blue-50 border border-sky-200 text-blue-600 flex items-center justify-center transition active:scale-95";
  micIcon.innerHTML = `<svg class="w-4 h-4" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M12 18.75a6 6 0 0 0 6-6v-1.5m-6 7.5a6 6 0 0 1-6-6v-1.5m6 7.5v3.75m-3.75 0h7.5M12 15.75a3 3 0 0 1-3-3V4.5a3 3 0 1 1 6 0v8.25a3 3 0 0 1-3 3Z"/></svg>`;
}

micToggleBtn.addEventListener("click", () => {
  if (isLive) stopLiveCounter();
  else startLiveCounter();
});

// --- Optional Text Fallback Command (auto-connects WebSocket if not yet open) ---
textCommandForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const txt = textCommandInput.value.trim();
  if (!txt) return;

  if (!playbackCtx) {
    playbackCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 24000 });
  }
  if (playbackCtx.state === "suspended") {
    await playbackCtx.resume();
  }
  nextPlayTime = playbackCtx.currentTime;

  appendTranscript("user", txt);
  showThinkingIndicator();
  textCommandInput.value = "";

  ensureWebSocket(() => {
    ws.send(JSON.stringify({ type: "text", text: txt }));
  });
});

// --- Telemetry & Modals ---
function updateTelemetry(t) {
  if (t.latency_ms) {
    latencyValue.textContent = `${t.latency_ms} ms`;
    const lb = document.getElementById("latencyBreakdown");
    if (lb) {
      const avg = t.avg_latency_ms ?? t.latency_ms;
      const turns = t.total_turns ?? 1;
      lb.innerHTML = `
        <div>Last Turn: ${t.latency_ms} ms (Target: &lt; 600 ms)</div>
        <div class="text-emerald-700 font-bold">Session Avg: ${avg} ms (${turns} turn${turns === 1 ? "" : "s"})</div>
      `;
    }
  }
  if (t.cost_display) {
    costValue.textContent = t.cost_display;
    const cb = document.getElementById("costBreakdown");
    if (cb && t.cached_tokens !== undefined) {
      const totalCost = t.total_cost_inr ?? t.cost_inr;
      const turns = t.total_turns ?? 1;
      const fx = t.usd_to_inr ? `₹${Number(t.usd_to_inr).toFixed(2)} (${t.fx_source || "FX"})` : "₹85.00";
      cb.innerHTML = `
        <div>Cached Input: ${Number(t.cached_tokens).toLocaleString("en-IN")} tok × $0.025/1M</div>
        <div>Uncached Input: ${Number(t.uncached_tokens).toLocaleString("en-IN")} tok × $0.10/1M</div>
        <div>Output: ${Number(t.output_tokens).toLocaleString("en-IN")} tok × $0.40/1M</div>
        <div class="text-blue-700 font-bold pt-0.5">Last Turn (× ${fx}): ₹${Number(t.cost_inr).toFixed(4)} (${t.cost_display})</div>
        <div class="text-slate-600 font-semibold">Session Total (${turns} turn${turns === 1 ? "" : "s"}): ₹${Number(totalCost).toFixed(4)}</div>
      `;
    }
  }
}

function showHitlModal(itemsOrPo) {
  const items = Array.isArray(itemsOrPo) ? itemsOrPo : [itemsOrPo];
  pendingHitlItems = items;
  pendingHitlPoId = items[0]?.po_id || null;
  isHitlPaused = true;
  if (isLive) {
    bargeInBadge.textContent = "⏸️ Paused for Approval";
    bargeInBadge.className = "shrink-0 text-[10px] px-2 py-1 rounded-md bg-amber-100 text-amber-800 font-semibold";
  }

  const titleEl = document.getElementById("hitlTitle");
  const listEl = document.getElementById("hitlCheckboxList");
  const first = items[0] || {};

  if (items.length > 1) {
    if (titleEl) titleEl.textContent = `Confirm Orders (${items.length} items)`;
    hitlDesc.textContent = "Select the items you want to confirm (unchecked items will be cancelled):";
    listEl.classList.remove("hidden");
    listEl.innerHTML = items
      .map(
        (it) => {
          const detail = it.hitl_type === "khata"
            ? (it.items_summary || "Udhaar")
            : `${it.quantity || ""} ${it.unit || ""}`.trim();
          const titleText = detail ? `${it.sku_name || it.customer_name} (${detail})` : (it.sku_name || it.customer_name);
          return `
      <label class="flex items-start gap-2.5 bg-sky-50/70 border border-sky-200 rounded-xl p-2.5 cursor-pointer hover:border-blue-500 transition">
        <input type="checkbox" class="hitl-item-cb mt-0.5 accent-blue-600" data-po-id="${it.po_id}" checked />
        <div class="text-xs leading-snug">
          <div class="font-bold text-slate-900">${titleText}</div>
          <div class="text-blue-700 font-semibold">₹${Number(it.total_cost_inr || it.amount_inr || 0).toLocaleString("en-IN")}</div>
        </div>
      </label>`;
        }
      )
      .join("");
    hitlConfirmBtn.textContent = "✓ Confirm Selected";
  } else {
    if (titleEl) {
      titleEl.textContent = first.hitl_type === "khata" ? "High-Value Udhaar Confirmation" : "Purchase Order Confirmation";
    }
    hitlDesc.textContent = first.hitl_prompt_hi || `₹${first.total_cost_inr || first.amount_inr} order ready hai — confirm karein?`;
    listEl.classList.add("hidden");
    listEl.innerHTML = "";
    hitlConfirmBtn.textContent = "✓ Confirm Order";
  }
  hitlModal.classList.remove("hidden");
}

async function resolveHitlFromUi(mode) {
  if (!pendingHitlItems.length && !pendingHitlPoId) return;
  const items = pendingHitlItems.length ? pendingHitlItems : [{ po_id: pendingHitlPoId }];
  hitlModal.classList.add("hidden");
  pendingHitlPoId = null;
  pendingHitlItems = [];

  let payloadItems;
  if (mode === "cancel") {
    payloadItems = items.map((it) => ({ po_id: it.po_id, decision: "cancel" }));
  } else {
    const checkboxes = document.querySelectorAll(".hitl-item-cb");
    if (checkboxes.length > 0) {
      payloadItems = Array.from(checkboxes).map((cb) => ({
        po_id: cb.dataset.poId,
        decision: cb.checked ? "confirm" : "cancel",
      }));
    } else {
      payloadItems = items.map((it) => ({ po_id: it.po_id, decision: "confirm" }));
    }
  }

  const res = await fetch("/api/hitl-batch", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ items: payloadItems }),
  });
  const data = await res.json();
  isHitlPaused = false;
  if (isLive) {
    bargeInBadge.textContent = "Listening...";
    bargeInBadge.className = "shrink-0 text-[10px] px-2 py-1 rounded-md bg-emerald-100 text-emerald-700 font-semibold";
  }
  if (data.audit_text) appendAuditCard(data.audit_text);
  if (data.state) renderState(data.state);
  if (ws && ws.readyState === WebSocket.OPEN) {
    const summary = payloadItems.map((p) => `${p.po_id}:${p.decision}`).join(", ");
    ws.send(JSON.stringify({ type: "hitl_resolved", po_id: summary, decision: mode }));
  }
}

hitlConfirmBtn.addEventListener("click", () => resolveHitlFromUi("confirm"));
hitlCancelBtn.addEventListener("click", () => resolveHitlFromUi("cancel"));

function showSummaryModal(summary) {
  latestDailySummary = summary;
  summaryText.textContent = summary.whatsapp_summary_text || "";
  summaryModal.classList.remove("hidden");
}

summaryQuickBtn.addEventListener("click", () => {
  if (latestDailySummary) showSummaryModal(latestDailySummary);
});
closeSummaryBtn.addEventListener("click", () => summaryModal.classList.add("hidden"));
copySummaryBtn.addEventListener("click", () => {
  navigator.clipboard.writeText(summaryText.textContent);
  copySummaryBtn.textContent = "✓ Copied!";
  setTimeout(() => (copySummaryBtn.textContent = "Copy for WhatsApp"), 1500);
});

resetDemoBtn.addEventListener("click", async () => {
  resetDemoBtn.disabled = true;
  const prevHtml = resetDemoBtn.innerHTML;
  resetDemoBtn.innerHTML = `<span class="inline-block animate-spin mr-1">⟳</span> Resetting...`;
  try {
    const res = await fetch("/api/reset-demo", { method: "POST" });
    const data = await res.json();
    resetTranscriptBubble();
    pendingHitlPoId = null;
    pendingHitlItems = [];
    hitlModal.classList.add("hidden");
    transcriptFeed.innerHTML = `
      <div class="bg-white border border-sky-100 rounded-xl p-3 text-xs text-slate-600 shadow-sm animate-fade-slide">
        <div class="text-[10px] uppercase tracking-wider text-blue-600 font-bold mb-1">VaniKhata Ready</div>
        Namaste! Bolkar ya likhkar apna khata, inventory, aur loan check karein.
      </div>
    `;
    if (data.state) renderState(data.state);
  } finally {
    resetDemoBtn.disabled = false;
    resetDemoBtn.innerHTML = prevHtml;
  }
});

// --- Render Control Tower State ---
function renderState(state) {
  latestDailySummary = state.daily_summary || latestDailySummary;
  const pendingPos = (state.erp_purchase_orders || []).filter((p) => p.status === "PENDING_APPROVAL");
  if (pendingHitlPoId && pendingHitlPoId.startsWith("PO-")) {
    if (pendingPos.length === 0) {
      hitlModal.classList.add("hidden");
      pendingHitlPoId = null;
      pendingHitlItems = [];
    } else if (!hitlModal.classList.contains("hidden") && pendingPos.length > pendingHitlItems.length) {
      showHitlModal(pendingPos);
    }
  }

  // 1. Customer Balances
  const balGrid = document.getElementById("customerBalancesGrid");
  const balances = state.customer_balances || [];
  balGrid.innerHTML = balances.length
    ? balances
        .map(
          (b) => `
      <div class="bg-sky-50/70 border border-sky-200 rounded-xl p-3 transition-all duration-200 hover:-translate-y-0.5 hover:shadow-sm animate-fade-slide">
        <div class="text-xs text-slate-500 font-medium">${b.customer_name}</div>
        <div class="text-lg font-extrabold ${b.net_udhaar > 0 ? "text-amber-600" : "text-emerald-600"}">
          ₹${Number(b.net_udhaar).toLocaleString("en-IN")}
        </div>
        <div class="text-[10px] text-slate-400">Net Udhaar</div>
      </div>`
        )
        .join("")
    : `<div class="col-span-full text-xs text-slate-500 bg-sky-50/50 border border-sky-100 rounded-xl p-3">No customer balances yet. Speak a transaction to start.</div>`;

  // 2. Ledger Table
  const ledgerBody = document.getElementById("ledgerTableBody");
  const ledgerRows = state.khata_ledger || [];
  ledgerBody.innerHTML = ledgerRows.length
    ? ledgerRows
        .map((row) => {
          const badgeColor =
            row.entry_type === "udhaar"
              ? "bg-amber-100 text-amber-800"
              : row.entry_type === "payment_received"
              ? "bg-emerald-100 text-emerald-800"
              : "bg-sky-100 text-blue-800";
          return `
      <tr class="hover:bg-sky-50/60 transition">
        <td class="px-4 py-2.5 font-semibold text-slate-800">
          ${row.customer_name}
          ${row.is_corrected ? '<span class="ml-1 text-[10px] px-1.5 py-0.5 rounded bg-rose-100 text-rose-700">Edited</span>' : ""}
        </td>
        <td class="px-4 py-2.5"><span class="px-2 py-0.5 rounded text-[10px] font-semibold ${badgeColor}">${row.entry_type}</span></td>
        <td class="px-4 py-2.5 text-slate-600">${row.items_summary}</td>
        <td class="px-4 py-2.5 text-right font-bold text-slate-900">₹${Number(row.amount_inr).toLocaleString("en-IN")}</td>
      </tr>`;
        })
        .join("")
    : `<tr><td colspan="4" class="px-4 py-8 text-center text-xs text-slate-400">No ledger entries yet — tap Voice Counter and speak a sale or udhaar.</td></tr>`;

  // 4. SKU Inventory Table (highlight low-stock rows in red)
  const skuBody = document.getElementById("skuTableBody");
  const skus = state.inventory_skus || [];
  const invBadge = document.getElementById("inventoryCountBadge");
  if (invBadge) invBadge.textContent = `${skus.length} SKUs`;
  skuBody.innerHTML = skus
    .map((s) => {
      const isLow = s.current_stock <= s.reorder_threshold;
      const rowClass = isLow
        ? "bg-rose-50 hover:bg-rose-100/70 border-l-4 border-l-rose-500 transition"
        : "hover:bg-sky-50/60 transition";
      return `
      <tr class="${rowClass}">
        <td class="px-3 py-2.5 font-mono text-[11px] ${isLow ? "text-rose-600 font-semibold" : "text-slate-500"}">${s.sku_code}</td>
        <td class="px-3 py-2.5 font-semibold text-slate-800">${s.name_en} <span class="text-slate-500 font-normal">(${s.name_hi})</span></td>
        <td class="px-3 py-2.5">
          <span class="px-2 py-0.5 rounded text-[11px] font-bold ${isLow ? "bg-rose-100 text-rose-700 border border-rose-200" : "bg-emerald-100 text-emerald-700"}">
            ${s.current_stock} ${s.unit} ${isLow ? "• LOW" : ""}
          </span>
        </td>
        <td class="px-3 py-2.5 text-right text-slate-700">₹${Number(s.unit_cost_inr).toLocaleString("en-IN")} <span class="text-[10px] text-slate-400">/${s.unit}</span></td>
        <td class="px-3 py-2.5 text-right font-semibold text-blue-700">₹${Number(s.retail_price_inr || 0).toLocaleString("en-IN")} <span class="text-[10px] text-slate-400">/${s.retail_unit_label || "unit"}</span></td>
        <td class="px-3 py-2.5 text-slate-500">${s.distributor_name}</td>
      </tr>`;
    })
    .join("");

  // 5. ERP Purchase Orders
  const erpList = document.getElementById("erpOrdersList");
  const pos = state.erp_purchase_orders || [];
  erpList.innerHTML = pos.length
    ? pos
        .map((po) => {
          const isPending = po.status === "PENDING_APPROVAL";
          const statusBadge = isPending
            ? "bg-amber-100 text-amber-800 border-amber-300"
            : po.status === "QUEUED_TO_ERP"
            ? "bg-emerald-100 text-emerald-800 border-emerald-300"
            : "bg-slate-100 text-slate-600 border-slate-300";
          const actionsHtml = isPending
            ? `<div class="flex gap-2 pt-1">
                <button onclick="window.resolveErpPo('${po.po_id}', 'confirm')" class="px-3 py-1 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-bold text-xs transition">✓ Confirm</button>
                <button onclick="window.resolveErpPo('${po.po_id}', 'cancel')" class="px-3 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold text-xs transition">✕ Cancel</button>
              </div>`
            : "";
          return `
      <div class="bg-sky-50/50 border border-sky-200 rounded-xl p-4 space-y-2 transition-all duration-200 hover:shadow-sm animate-fade-slide">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="font-bold text-sm text-slate-900">${po.po_id} — ${po.sku_name} (Qty: ${po.quantity})</div>
          <div class="flex items-center gap-2">
            <span class="font-bold text-blue-700 text-sm">₹${Number(po.total_cost_inr).toLocaleString("en-IN")}</span>
            <span class="px-2.5 py-0.5 rounded-full text-[11px] font-bold border ${statusBadge}">${po.status}</span>
          </div>
        </div>
        ${actionsHtml}
        <details class="text-[11px] text-slate-500">
          <summary class="cursor-pointer hover:text-blue-600 font-medium">View ERP JSON Payload</summary>
          <pre class="mt-2 bg-white border border-sky-100 rounded-lg p-2.5 text-blue-700 overflow-x-auto">${JSON.stringify(po.erp_payload, null, 2)}</pre>
        </details>
      </div>`;
        })
        .join("")
    : `<div class="text-xs text-slate-500 bg-sky-50/50 border border-sky-100 rounded-xl p-4">No distributor purchase orders yet. Say e.g. "Parle-G ke 10 peti order kar do".</div>`;

window.resolveErpPo = async (poId, decision) => {
  const res = await fetch(`/api/hitl/${poId}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ decision }),
  });
  const data = await res.json();
  if (data.state) renderState(data.state);
};

  // 6. NBFC Credit Profile
  const credit = state.nbfc_credit_profile || {};
  document.getElementById("creditScore").textContent = `${credit.eligibility_score ?? "--"} / 100`;
  document.getElementById("creditTier").textContent = credit.interest_tier || "--";
  document.getElementById("creditLimit").textContent = `₹${Number(credit.max_loan_limit_inr || 0).toLocaleString("en-IN")}`;
  document.getElementById("creditCashflow").textContent = `₹${Number(credit.monthly_verified_cashflow_inr || 0).toLocaleString("en-IN")}`;
  document.getElementById("creditRecovery").textContent = `Udhaar Recovery: ${Math.round((credit.udhaar_recovery_rate || 0) * 100)}%`;

  const citationsList = document.getElementById("creditCitationsList");
  citationsList.innerHTML = (credit.citations || [])
    .map(
      (c) => `
      <li class="flex items-start gap-2 bg-sky-50/60 border border-sky-100 rounded-lg p-2.5">
        <span class="text-blue-600 font-bold">✓</span>
        <span>${c}</span>
      </li>`
    )
    .join("");
}

// Initial hydration
fetch("/api/state")
  .then((r) => r.json())
  .then((state) => {
    renderState(state);
    if (state.chat_history && state.chat_history.length > 0) {
      state.chat_history.forEach((m) => {
        resetTranscriptBubble();
        appendTranscript(m.role, m.text);
      });
      resetTranscriptBubble();
    }
  })
  .catch((err) => console.error("Initial state load failed:", err));
