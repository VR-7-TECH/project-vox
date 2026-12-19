// Mono 16 kHz, signed little-endian PCM. Stop posting after 15 seconds even if the UI stalls.
class VoxCapture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.remaining = 15 * 16000;
  }
  process(inputs) {
    const channel = inputs[0]?.[0];
    if (!channel || !this.remaining) return this.remaining > 0;
    const length = Math.min(this.remaining, channel.length);
    const pcm = new DataView(new ArrayBuffer(length * 2));
    for (let i = 0; i < length; ++i)
      pcm.setInt16(i * 2, Math.round(32767 * Math.max(-1, Math.min(1, channel[i]))), true);
    this.remaining -= length;
    this.port.postMessage(pcm.buffer, [pcm.buffer]);
    return this.remaining > 0;
  }
}
registerProcessor("vox-capture", VoxCapture);
