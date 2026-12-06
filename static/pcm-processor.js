class PcmProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this._bufferSize = 1024;
    this._buffer = new Float32Array(this._bufferSize);
    this._index = 0;
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || input.length === 0) return true;
    const channel = input[0];
    if (!channel) return true;

    for (let i = 0; i < channel.length; i++) {
      this._buffer[this._index++] = channel[i];
      if (this._index >= this._bufferSize) {
        this._flush();
      }
    }
    return true;
  }

  _flush() {
    const pcm16 = new Int16Array(this._bufferSize);
    let sumSq = 0;
    for (let i = 0; i < this._bufferSize; i++) {
      const s = Math.max(-1, Math.min(1, this._buffer[i]));
      sumSq += s * s;
      pcm16[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
    }
    const rms = Math.sqrt(sumSq / this._bufferSize);
    this.port.postMessage({ pcm: pcm16.buffer, rms }, [pcm16.buffer]);
    this._index = 0;
  }
}

registerProcessor("pcm-processor", PcmProcessor);
