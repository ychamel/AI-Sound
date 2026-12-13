// Connect the audition transport, inspection rows and listening notes.
import {RATE} from './clock.js';
import {transport} from './mixer.js';
import {cueSheet, button} from './notes.js';
import {draw} from './waves.js';

const $ = id => document.getElementById(id);
const seconds = frame => (frame/RATE).toFixed(3) + ' s';
const pressed = (el, on) => el.setAttribute('aria-pressed', String(on));
const report = error => { $('error').textContent = error.message; };

async function json(route, optional = false) {
  const response = await fetch('/api/' + route);
  if (optional && response.status === 404) return null;
  if (!response.ok) throw new Error('Cannot load ' + route + '. Check the review server.');
  return response.json();
}

export function diagnosticEntry(diagnostics, profile, key) {
  return diagnostics?.entries?.[profile + '.' + key];
}

function page(ctx) {
  const canvas = document.querySelector('canvas');
  const audio = transport(ctx);
  const {state} = audio;
  let manifest, diagnostics, bounds, channels, loading = false, toast;
  const expanded = new Set();

  function notify(message) {
    clearTimeout(toast);
    $('status').textContent = message;
    toast = setTimeout(() => { $('status').textContent = ''; }, 2400);
  }

  function waveform() {
    if (channels) draw(canvas, channels, manifest.frames, state().loop, manifest.markers, sheet.rows());
  }

  function monitor() {
    const {variant, muted, soloed} = state();
    for (const id of ['A','B']) pressed($(id), id === variant);
    const tracks = audio.selected();
    for (const row of $('layers').querySelectorAll('.track')) {
      const key = row.dataset.key;
      const [expand, mute, solo] = row.querySelectorAll('button');
      pressed(mute, muted.includes(key));
      pressed(solo, soloed.includes(key));
      const db = tracks[key].db;
      row.querySelector('meter').value = Number.isFinite(db) ? db : -60;
      row.querySelector('small').textContent = Number.isFinite(db) ? db.toFixed(1) : '−∞';
      expansion(expand, row.nextElementSibling, key);
    }
    channels = audio.waveform();
    waveform();
  }

  function expansion(expand, panel, key) {
    expand.ariaExpanded = String(expanded.has(key));
    expand.textContent = (expanded.has(key) ? '▾ ' : '▸ ') + key;
    panel.hidden = !expanded.has(key);
    if (!panel.hidden) inspect(panel, key);
  }

  function inspect(panel, key) {
    panel.replaceChildren();
    const profile = manifest.variants.find(v => v.id === state().variant).profile;
    const entry = diagnosticEntry(diagnostics, profile, key);
    for (const name of ['spectrogram','phase']) {
      const path = entry?.[name]?.image;
      if (!path) continue;
      const img = new Image();
      img.alt = profile + ' ' + key + ' ' + name;
      img.src = '/files/a/diagnostics/' + encodeURIComponent(path.split('/').pop()) + '?v=' + manifest.revision;
      panel.append(img);
    }
    if (!panel.childElementCount) panel.textContent = 'Generate diagnostics for this review to inspect the layer.';
  }

  function layers() {
    $('layers').replaceChildren();
    for (const key of ['mix', ...manifest.layer_order]) {
      const row = document.createElement('div');
      row.className = 'track';
      row.dataset.key = key;
      const meter = document.createElement('meter');
      meter.min = -60;
      meter.max = 0;
      meter.ariaLabel = key + ' peak in dBFS';
      row.append(button(key, key + ' diagnostics', event => {
        if (expanded.has(key)) expanded.delete(key);
        else expanded.add(key);
        expansion(event.currentTarget, row.nextElementSibling, key);
      }), meter, document.createElement('small'),
      button('M','Mute ' + key, () => controller.toggleMute(key)),
      button('S','Solo ' + key, () => controller.toggleSolo(key)));
      $('layers').append(row, document.createElement('div'));
    }
  }

  function metrics(data) {
    $('metrics').replaceChildren();
    if (!data) $('metrics').textContent = 'No measurements available.';
    for (const [key,value] of Object.entries(data ?? {})) {
      const row = document.createElement('pre');
      row.textContent = key + ': ' + JSON.stringify(value, null, 2);
      $('metrics').append(row);
    }
  }

  function setLoop(a,b) {
    if (a == null || b == null) audio.setLoop(null);
    else {
      if (!Number.isInteger(a) || !Number.isInteger(b) || a < 0 || a >= b || b > manifest.frames) {
        return notify('Choose a start before the end.');
      }
      bounds = [a,b];
      audio.setLoop(bounds);
    }
    $('start').textContent = 'In · ' + seconds(bounds[0]);
    $('end').textContent = 'Out · ' + seconds(bounds[1]);
    pressed($('loop'), Boolean(state().loop));
    waveform();
  }

  const controller = {
    state, play:audio.play, pause:audio.pause, seek:frame => audio.seek(frame), setLoop,
    setVariant(id) {
      if (id !== 'A' && id !== 'B') return;
      audio.setVariant(id);
      monitor();
    },
    toggleMute(key) { audio.toggle(key,false); monitor(); },
    toggleSolo(key) { audio.toggle(key,true); monitor(); },
    addNote:text => sheet.add(text),
    bound(index,frame) {
      const next = bounds.slice();
      next[index] = frame;
      setLoop(...next);
    }
  };
  const sheet = cueSheet(controller, waveform, report);

  async function refresh() {
    if (loading) return;
    loading = true;
    try {
      const next = await json('manifest');
      if (next.revision === manifest?.revision) return;
      const [images, measurements] = await Promise.all([
        next.has_diagnostics && json('diagnostics', true),
        next.has_metrics && json('metrics', true)
      ]);
      await audio.load(next);
      if (manifest) notify('Audio updated');
      if (!bounds || bounds[1] > next.frames) bounds = [0,next.frames];
      manifest = next;
      diagnostics = images;
      $('target').textContent = next.target;
      $('duration').textContent = 'Time (s) · 0 – ' + seconds(next.frames);
      $('scrub').max = next.frames;
      for (const {id,label} of next.variants) $(id).textContent = label;
      metrics(measurements);
      sheet.configure(next);
      layers();
      monitor();
      setLoop(...(state().loop || []));
    } finally {
      loading = false;
    }
  }

  function tick() {
    const {frame, playing} = state();
    $('scrub').value = frame;
    $('time').textContent = seconds(frame);
    $('frame').textContent = 'Frame ' + frame;
    $('head').style.left = Math.min(99.5, frame/manifest.frames*100) + '%';
    if ($('play').ariaPressed !== String(playing)) {
      pressed($('play'), playing);
      $('play').ariaLabel = playing ? 'Pause' : 'Play';
      $('play').textContent = playing ? 'Ⅱ Pause' : '▶ Play';
    }
    requestAnimationFrame(tick);
  }

  function bind() {
    $('play').onclick = () => state().playing ? controller.pause() : controller.play().catch(report);
    $('loop').onclick = () => setLoop(...(state().loop ? [] : bounds));
    $('start').onclick = () => controller.bound(0,state().frame);
    $('end').onclick = () => controller.bound(1,state().frame);
    $('scrub').oninput = event => controller.seek(event.target.valueAsNumber);
    $('add').onclick = () => controller.addNote();
    for (const id of ['A','B']) $(id).onclick = () => controller.setVariant(id);
    const scrub = event => {
      const rect = canvas.getBoundingClientRect();
      controller.seek((event.clientX - rect.left) / rect.width * manifest.frames);
    };
    canvas.onpointerdown = event => { canvas.setPointerCapture(event.pointerId); scrub(event); };
    canvas.onpointermove = event => {
      if (canvas.hasPointerCapture(event.pointerId)) scrub(event);
    };
    document.addEventListener('keydown', event => {
      if (event.altKey || event.ctrlKey || event.metaKey || event.target.matches('textarea,select,input:not([type=range])')) return;
      const key = event.key.toLowerCase();
      const layer = event.target.closest('.track')?.dataset.key;
      if (key === ' ') $('play').click();
      else if (key === 'a' || key === 'b') controller.setVariant(key.toUpperCase());
      else if (key === 'l') $('loop').click();
      else if (key === 'n') controller.addNote();
      else if (key === 'm' && layer) controller.toggleMute(layer);
      else if (key === 's' && layer) controller.toggleSolo(layer);
      else if (key === 'arrowleft' || key === 'arrowright') {
        controller.seek(state().frame + (key === 'arrowleft' ? -1 : 1) * RATE * (event.shiftKey ? 1 : .1));
      } else return;
      event.preventDefault();
    });
    const poll = () => refresh().catch(error => notify(error.message));
    setInterval(poll, 2000);
    document.addEventListener('visibilitychange', poll);
    window.addEventListener('focus', poll);
    window.addEventListener('resize', waveform);
    tick();
  }

  controller.ready = Promise.all([refresh(), sheet.load()]).then(bind);
  controller.ready.catch(report);
  return controller;
}

if (typeof window !== 'undefined') {
  try {
    if (!window.AudioContext) throw new Error('AudioContext unavailable. Use a browser with Web Audio.');
    const ctx = new AudioContext({sampleRate:RATE});
    for (const event of ['pointerdown','keydown']) {
      document.addEventListener(event, () => ctx.resume().catch(report), {once:true});
    }
    window.tideReview = page(ctx);
  } catch (error) {
    report(error);
  }
}
