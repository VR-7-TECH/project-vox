"use strict";

// This surface can fill the text box only. It never submits a buyer turn.
function setupDictation({ token, session, ready }) {
  const mic = document.getElementById("mic");
  const note = document.getElementById("micInfo");
  const field = document.getElementById("entry");
  const submit = document.getElementById("submit");
  const hint = "Practice only · Up to 15 seconds on this computer. Never speak a PIN or personal details.";
  let active = null;
  function stopDevice(op) {
    clearTimeout(op.timer);
    op.stream?.getTracks().forEach((track) => track.stop());
    op.node?.disconnect();
    op.source?.disconnect();
    if (op.audio && op.audio.state !== "closed") op.audio.close().catch(() => {});
  }
  function reset(message = hint) {
    if (active) {
      stopDevice(active);
      active.abort.abort();
      active.frames = [];
      active = null;
      submit.disabled = false;
      field.readOnly = false;
    }
    mic.textContent = "Dictate";
    mic.setAttribute("aria-pressed", "false");
    mic.disabled = false;
    note.className = "";
    note.textContent = message;
  }
  async function finish(op) {
    if (active !== op || op.phase !== "listening") return;
    op.phase = "processing";
    stopDevice(op);
    const body = new Blob(op.frames, { type: "application/octet-stream" });
    op.frames = [];
    if (body.size < 8000) {
      reset("Too short. Click Dictate, speak after Listening appears, then click Stop.");
      return;
    }
    note.className = "";
    note.textContent = "Transcribing locally…";
    mic.disabled = true;
    mic.setAttribute("aria-pressed", "false");
    op.timer = setTimeout(() => op.abort.abort(), 12000);
    try {
      const response = await fetch("/api/transcribe", {
        method: "POST",
        headers: { Authorization: "Bearer " + token() },
        body, signal: op.abort.signal,
      });
      if (active !== op) return;
      if (response.status === 429) {
        reset("Dictation paused. Type instead, or try again in a minute.");
        return;
      }
      if (!response.ok) throw Error();
      const result = await response.json();
      if (active !== op) return;
      if (!ready() || op.id !== session() || field.value.trim() || document.hidden) {
        reset();
        return;
      }
      clearTimeout(op.timer);
      if (result.low_contrast) {
        reset("Too much background noise or too little speech. Nothing was entered. Type your request or use the keypad to correct a quantity.");
        note.className = "recording";
      } else if (!result.draft) {
        reset("I couldn't match that. Try a short phrase in a quiet place, or type it.");
      } else {
        const checked = await VoxQuantityReview.choose(result.draft);
        if (active !== op) return;
        if (!ready() || op.id !== session() || field.value.trim() || document.hidden) {
          reset();
          return;
        }
        field.value = checked;
        reset(checked ? "Check the words and quantities. Edit if needed, then press Send." : "Dictation discarded.");
      }
      field.focus();
    } catch {
      if (active === op) reset("Dictation unavailable. No order action was sent. You can type.");
    }
  }
  async function start() {
    if (!ready() || mic.hidden || document.hidden) return;
    if (field.value.trim()) {
      note.textContent = "Clear or send the existing text before dictating.";
      return;
    }
    if (!navigator.mediaDevices?.getUserMedia || !window.AudioWorkletNode ||
        location.hostname !== "127.0.0.1") {
      reset("Use the private local link in Chrome or Edge, or type instead.");
      return;
    }
    window.speechSynthesis?.cancel();
    const op = { id: session(), frames: [], abort: new AbortController(), phase: "starting" };
    active = op;
    field.readOnly = true;
    submit.disabled = true;
    mic.textContent = "Cancel";
    mic.setAttribute("aria-pressed", "true");
    note.textContent = "Allow microphone access for this visit. Wait for Listening.";
    try {
      op.audio = new AudioContext({ sampleRate: 16000 });
      await op.audio.resume();
      if (active !== op) return;
      await op.audio.audioWorklet.addModule("/ui/capture.js");
      if (active !== op) return;
      op.stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true }, video: false,
      });
      if (active !== op) {
        stopDevice(op);
        return;
      }
      if (op.audio.sampleRate !== 16000) throw Error();
      op.source = op.audio.createMediaStreamSource(op.stream);
      op.node = new AudioWorkletNode(op.audio, "vox-capture", { numberOfOutputs: 0 });
      op.node.port.onmessage = ({ data }) => {
        if (active === op && op.phase === "listening") op.frames.push(data);
      };
      op.source.connect(op.node);
      op.phase = "listening";
      mic.textContent = "Stop";
      note.textContent = "Listening locally · Click Stop when you finish. Audio stops at 15 seconds.";
      note.className = "recording";
      op.timer = setTimeout(() => finish(op), 15000);
    } catch {
      if (active === op) reset("Microphone unavailable. Check browser permissions or type instead.");
    }
  }
  mic.onclick = () => {
    if (!active) start();
    else if (active.phase === "listening") finish(active);
    else reset();
  };
  document.addEventListener("visibilitychange", () => { if (document.hidden) reset(); });
  window.addEventListener("pagehide", () => reset());
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && active) reset(); });
  return {
    show(visible) {
      if (!visible || mic.hidden) reset();
      mic.hidden = note.hidden = !visible;
    },
    cancel: () => reset(),
    active: () => !!active,
  };
}
