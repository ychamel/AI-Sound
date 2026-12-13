// Prefer the rendered mix until the listener isolates tracks.
import {RATE, frameAt, seek, setLoop} from './clock.js';

export function gains(active, muted, soloed, layers) {
  const solo = soloed.size > 0;
  const mix = solo ? soloed.has('mix') : !muted.size;
  const entries = layers.map(key => {
    const audible = solo ? soloed.has(key) : !muted.has(key) && !muted.has('mix');
    return [key, Number(active && !mix && audible)];
  });
  return {mix: Number(active && mix), layers: Object.fromEntries(entries)};
}

export function sumLayersForDisplay(samples, levels) {
  if (levels.mix) return samples.mix;
  const sum = new Float32Array(samples.mix.length);
  for (const [key, gain] of Object.entries(levels.layers)) {
    if (!gain) continue;
    const channel = samples[key];
    for (let i = 0; i < sum.length; i++) sum[i] += channel[i] * gain;
  }
  return sum;
}

export function peak(buffer) {
  let max = 0;
  for (let c = 0; c < buffer.numberOfChannels; c++) {
    const data = buffer.getChannelData(c);
    for (let i = 0; i < data.length; i++) max = Math.max(max, Math.abs(data[i]));
  }
  return 20 * Math.log10(max);
}

// Keep active sources alive until every replacement buffer has decoded.
export function transport(ctx) {
  const master = ctx.createGain();
  master.connect(ctx.destination);
  const muted = new Set(), soloed = new Set();
  let variant = 'A', manifest, tracks = [], cache = new Map();
  let clock = {playing:false, startFrame:0, startCtxTime:0, frames:0, loop:null};

  function state() {
    return {...frameAt(clock, ctx.currentTime), variant, muted:[...muted], soloed:[...soloed],
      loop:clock.loop?.slice() ?? null, revision:manifest?.revision, ctxState:ctx.state};
  }

  function levels(id) {
    return gains(id === variant, muted, soloed, manifest.layer_order);
  }

  function applyLevels(ramp = true) {
    const now = ctx.currentTime;
    for (const {id, key, node} of tracks) {
      const value = levels(id);
      const target = key === 'mix' ? value.mix : value.layers[key];
      if (ramp) {
        if (node.gain.cancelAndHoldAtTime) node.gain.cancelAndHoldAtTime(now);
        else {
          const current = node.gain.value;
          node.gain.cancelScheduledValues(now);
          node.gain.setValueAtTime(current, now);
        }
        node.gain.linearRampToValueAtTime(target, now + .005);
      } else node.gain.value = target;
    }
  }

  function applyLoop(source) {
    if (clock.loop) {
      source.loopStart = clock.loop[0] / RATE;
      source.loopEnd = clock.loop[1] / RATE;
    }
    source.loop = Boolean(clock.loop);
  }

  function stop() {
    for (const track of tracks) {
      track.source?.stop();
      track.source = null;
    }
  }

  function move(frame, playing = state().playing) {
    stop();
    const when = ctx.currentTime + (playing ? .01 : 0);
    clock = seek({...clock, playing}, frame, when);
    const offset = frameAt(clock, when).frame / RATE;
    if (!playing) return;
    for (const track of tracks) {
      const source = track.source = ctx.createBufferSource();
      source.buffer = track.buffer;
      source.connect(track.node);
      applyLoop(source);
      source.start(when, offset);
    }
  }

  async function decode(file) {
    const response = await fetch(file.url, {mode:'same-origin'});
    if (!response.ok) throw new Error('Cannot load ' + file.url);
    const buffer = await ctx.decodeAudioData(await response.arrayBuffer());
    return {buffer, db:peak(buffer)};
  }

  async function load(next) {
    const fresh = new Map();
    const replacements = await Promise.all(next.variants.flatMap(({id, mix, layers}) =>
      Object.entries({mix, ...layers}).map(async ([key, file]) => {
        const hash = file.sha256;
        if (!fresh.has(hash)) fresh.set(hash, cache.get(hash) ?? decode(file));
        return {id, key, node:ctx.createGain(), ...await fresh.get(hash)};
      })
    ));
    const current = state();
    stop();
    for (const track of tracks) track.node.disconnect();
    tracks = replacements;
    cache = fresh;
    manifest = next;
    for (const track of tracks) track.node.connect(master);
    for (const set of [muted, soloed]) {
      for (const key of set) if (!tracks.some(t => t.key === key)) set.delete(key);
    }
    clock.frames = next.frames;
    if (clock.loop?.[1] > next.frames) clock.loop = null;
    applyLevels(false);
    move(current.frame, current.playing);
  }

  function selected() {
    return Object.fromEntries(tracks.filter(t => t.id === variant).map(t => [t.key,t]));
  }

  function waveform() {
    const buffers = Object.entries(selected());
    return [0,1].map(c => sumLayersForDisplay(Object.fromEntries(
      buffers.map(([key, track]) => [key, track.buffer.getChannelData(c)])
    ), levels(variant)));
  }

  return {
    load, state, selected, waveform, seek:move,
    async play() {
      await ctx.resume();
      const current = state();
      if (!current.playing) move(current.frame === clock.frames ? 0 : current.frame, true);
    },
    pause() { move(state().frame, false); },
    setLoop(loop) {
      clock = setLoop(clock, loop, ctx.currentTime);
      for (const {source} of tracks) if (source) applyLoop(source);
    },
    setVariant(id) { variant = id; applyLevels(); },
    toggle(key, solo) {
      if (!tracks.some(track => track.key === key)) return;
      const set = solo ? soloed : muted;
      // Mix and stem solos are mutually exclusive to avoid doubling audio.
      if (solo && key === 'mix' && !set.has(key)) set.clear();
      if (solo && key !== 'mix') set.delete('mix');
      if (set.has(key)) set.delete(key);
      else set.add(key);
      applyLevels();
    }
  };
}
