// Example test script: the body of an async function run inside the page.
// Builds a 1 s, 48 kHz stereo PCM16 WAV, decodes it, plays it for 300 ms and reports the clock.
function wav48kStereo(seconds) {
  const rate = 48000, frames = rate * seconds, bytes = frames * 4;
  const view = new DataView(new ArrayBuffer(44 + bytes));
  const ascii = (at, s) => [...s].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)));
  ascii(0, 'RIFF'); view.setUint32(4, 36 + bytes, true); ascii(8, 'WAVE');
  ascii(12, 'fmt '); view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 2, true);
  view.setUint32(24, rate, true); view.setUint32(28, rate * 4, true); view.setUint16(32, 4, true); view.setUint16(34, 16, true);
  ascii(36, 'data'); view.setUint32(40, bytes, true);
  for (let f = 0; f < frames; f++) {
    const s = Math.round(8000 * Math.sin(2 * Math.PI * 440 * f / rate));
    view.setInt16(44 + f * 4, s, true); view.setInt16(46 + f * 4, s, true);
  }
  return view.buffer;
}

const ctx = new AudioContext();
await ctx.resume();
const buffer = await ctx.decodeAudioData(wav48kStereo(1));
const source = new AudioBufferSourceNode(ctx, { buffer });
source.connect(ctx.destination);
const startedAt = ctx.currentTime;
source.start();
document.getElementById('play').click();
document.getElementById('status').textContent = 'playing';
await new Promise((r) => setTimeout(r, 300));
console.log('played', (ctx.currentTime - startedAt).toFixed(3), 's');
return {
  state: ctx.state,
  sampleRate: ctx.sampleRate,
  decoded: { rate: buffer.sampleRate, channels: buffer.numberOfChannels, seconds: buffer.duration },
  currentTime: ctx.currentTime,
  advanced: ctx.currentTime > 0.2,
};
