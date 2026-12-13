// Measure the live Web Audio graph, then save a cue and wait for a new render.
const page = window.tideReview;
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const find = selector => document.querySelector(selector);
function check(condition, message) {
  if (!condition) throw new Error(message);
}

if (!page) {
  const error = find('#error').textContent;
  if (!window.AudioContext || error.includes('AudioContext')) {
    return {blocked: error || 'AudioContext unavailable'};
  }
  throw new Error(error || 'Missing window.tideReview');
}
await page.ready;
const {state} = page;
if (state().ctxState !== 'running') {
  document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Shift'}));
  await sleep(500);
  if (state().ctxState !== 'running') {
    return {blocked: 'AudioContext remained ' + state().ctxState + ' after resume'};
  }
}

const manifest = await (await fetch('/api/manifest')).json();
const rate = manifest.sample_rate;
const names = manifest.variants.flatMap(({id}) =>
  ['mix', ...manifest.layer_order].map(key => id + '.' + key)
);
// Sources connect in manifest order. Keep their real GainNodes for inspection.
const nodes = [];
const connect = AudioNode.prototype.connect;
AudioNode.prototype.connect = function(destination, ...args) {
  if (this instanceof AudioBufferSourceNode) nodes.push(destination);
  return connect.call(this, destination, ...args);
};
try {
  await page.play();
} finally {
  AudioNode.prototype.connect = connect;
}
check(nodes.length === names.length, 'Unexpected source count: ' + nodes.length);
const ctx = nodes[0].context;
check(ctx.sampleRate === rate, 'Unexpected context rate ' + ctx.sampleRate);

async function gains(expected) {
  await sleep(40); // Let scheduled gain ramps finish on the audio thread.
  const audible = names.filter((_, i) => nodes[i].gain.value > 0);
  check(audible.join() === expected.join(), 'Expected ' + expected + ', heard ' + audible);
}

function sample() {
  // Retry if an audio quantum elapsed between the clock and frame reads.
  for (let attempt = 0; attempt < 5; attempt++) {
    const time = ctx.currentTime;
    const snapshot = state();
    if (time === ctx.currentTime) return {time, ...snapshot};
  }
  throw new Error('Could not sample frame and context in the same audio quantum');
}
function drift(a, b) {
  return b.frame - a.frame - Math.round((b.time - a.time) * rate);
}

await gains(['A.mix']);
const first = sample();
await sleep(600);
const before = sample();
const advanced = before.frame - first.frame;
check(before.playing && before.variant === 'A', 'Expected A playing');
check(Math.abs(advanced / rate - 0.6) <= 0.06 && Math.abs(drift(first, before)) <= rate * 0.06,
  '600 ms playback advanced ' + advanced + ' frames');
find('#B').click();
const after = sample();
const switchError = drift(before, after);
check(after.playing && after.variant === 'B' && Math.abs(switchError) <= 128,
  'A/B switch lost continuity: ' + JSON.stringify({before, after}));
await gains(['B.mix']);
check(Math.abs(drift(before, sample())) <= 128, 'Playback restarted after switch');

find('[aria-label="Mute score"]').click();
check(state().muted.join() === 'score', 'Score mute failed');
await gains(manifest.layer_order.filter(key => key !== 'score').map(key => 'B.' + key));
find('[aria-label="Solo ambience"]').click();
check(state().soloed.join() === 'ambience', 'Ambience solo failed');
await gains(['B.ambience']);

page.pause();
page.seek(100000);
check(state().frame === 100000, 'Seek failed');
page.setLoop(96000, 100000);
await page.play();
let previous = state().frame;
let wraps = 0;
const start = performance.now();
do {
  await sleep(10);
  const {frame, playing} = state();
  check(playing && frame >= 96000 && frame < 100000, 'Outside loop at ' + frame);
  if (frame < previous) wraps++;
  previous = frame;
} while (performance.now() - start < 800);
check(wraps > 0, 'Loop never wrapped');

page.pause();
page.seek(98000);
const parked = state();
check(parked.frame === 98000 && parked.variant === 'B' && parked.loop.join() === '96000,100000',
  'Unexpected parked state ' + JSON.stringify(parked));
const text = 'Check ambience here';
find('#add').click();
find('#notes textarea').value = text;
const saved = performance.now();
find('#notes .save').click();
while (state().revision === parked.revision && performance.now() - saved < 5000) await sleep(25);
const refreshMs = Math.round(performance.now() - saved);
const refreshed = state();
check(refreshMs <= 5000 && refreshed.revision && refreshed.revision !== parked.revision,
  'No new revision within 5 s. ' + find('#error').textContent);
for (const key of ['frame', 'playing', 'variant', 'loop', 'muted', 'soloed']) {
  check(JSON.stringify(parked[key]) === JSON.stringify(refreshed[key]), 'Refresh changed ' + key);
}
return {advanced, contextFrames: advanced - drift(first, before), switchError,
  switchDelta: after.frame - before.frame, wraps, refreshMs, revision: refreshed.revision,
  frame: parked.frame, text};
