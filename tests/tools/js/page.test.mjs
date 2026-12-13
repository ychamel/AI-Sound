// Exercise transport, monitoring, annotation persistence and page structure.
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {frameAt, seek, setLoop} from '../../../tide/review/static/clock.js';
import {gains, sumLayersForDisplay} from '../../../tide/review/static/mixer.js';
import {columns} from '../../../tide/review/static/waves.js';
import {notesClient} from '../../../tide/review/static/notes.js';

test('clock anchors changes, wraps half-open and stops exactly at end', () => {
  const start = {startCtxTime: 4, startFrame: 0, playing: true, loop: null, frames: 96000};
  const loop = setLoop(start, [24000, 48000], 4.75);
  assert.equal(frameAt(loop, 4.75).frame, 36000);
  assert.equal(frameAt(loop, 5).frame, 24000);
  assert.equal(frameAt(loop, 10.25).frame, 36000);
  const moved = seek(loop, 47999, 11);
  assert.equal(frameAt(moved, 11 + 1/48000).frame, 24000);
  assert.deepEqual(frameAt(setLoop(moved, null, 11), 13), {frame: 96000, playing: false});
  assert.equal(frameAt({...start, playing: false}, 8).frame, 0);
});

for (const active of [false, true]) {
  for (const mute of [false, true]) {
    for (const solo of [false, true]) {
      test(`active ${active} mute ${mute} solo ${solo}`, () => {
        const result = gains(active, new Set(mute ? ['x'] : []), new Set(solo ? ['x'] : []), ['x','y']);
        assert.deepEqual(result, {
          mix: Number(active && !mute && !solo),
          layers: {x: Number(active && solo), y: Number(active && mute && !solo)}
        });
      });
    }
  }
}

test('display sums audible samples before reducing each column', () => {
  const samples = sumLayersForDisplay({mix:[0,0,0,0,0], x:[1,2,3,4,5], y:[-2,-2,-2,-2,-2]},
    {mix:0, layers:{x:1,y:1}});
  assert.deepEqual(columns(samples, 2), [[-1,0],[1,3]]);
  assert.deepEqual(columns([2], 2), [[2,2],[2,2]]);
});

test('conflict reloads and reapplies change without dropping another listener', async () => {
  let revision = '0';
  const client = notesClient(async (url, options) => {
    assert.equal(url, '/api/notes');
    if (!options) return Response.json({revision, notes: revision === '0' ? [] : [{id:'other'}]});
    const body = JSON.parse(options.body);
    assert.equal(options.method, 'PUT');
    assert.equal(body.base_revision, revision);
    if (revision === '0') {
      revision = '1';
      return new Response(null, {status:409});
    }
    return Response.json({revision:'2', notes:body.notes});
  });
  await client.load();
  assert.deepEqual(await client.update(rows => [...rows,{text:'mine'}]), [{id:'other'},{text:'mine'}]);
});

test('module entry, unique ids and named controls', () => {
  const html = readFileSync(new URL('../../../tide/review/static/index.html', import.meta.url),'utf8');
  assert.match(html, /<script type="module" src="\/static\/app.js"/);
  const ids = [...html.matchAll(/\bid="([^"]+)"/g)].map(m => m[1]);
  assert.equal(new Set(ids).size, ids.length);
  for (const [tag] of html.matchAll(/<(?:button|input|select|textarea)\b[^>]*>/g)) {
    assert.match(tag, /aria-label="[^"]+"/);
  }
});

test('all tracks share starts, live switches preserve sources and refresh decodes by hash', async t => {
  const {transport} = await import('../../../tide/review/static/mixer.js');
  const starts = [], ramps = [], requests = [];
  t.mock.method(globalThis, 'fetch', async url => {
    requests.push(url);
    return new Response('audio');
  });
  const ctx = {
    currentTime: 0,
    resume() {},
    createGain: () => ({
      connect() {}, disconnect() {},
      gain: {cancelAndHoldAtTime() {}, linearRampToValueAtTime(value,time) { ramps.push(time); }}
    }),
    createBufferSource: () => ({
      connect() {}, stop() {}, start(when,offset) { starts.push({when,offset,source:this}); }
    }),
    decodeAudioData: () => ({numberOfChannels:2, getChannelData: () => new Float32Array(1)})
  };
  const file = url => ({url, sha256:url});
  const variants = ['A','B'].map(id => ({id, mix:file(id), layers:{score:file('score')}}));
  const manifest = {variants, layer_order:['score'], frames:96000};
  const audio = transport(ctx);
  await audio.load(manifest);
  assert.deepEqual(requests, ['A','score','B']);
  audio.seek(12000);
  await audio.play();
  ctx.currentTime = starts[0].when + 0.25;
  audio.setVariant('B');
  audio.toggle('score',true);
  audio.setLoop([0,48000]);
  assert.equal(starts.length,4);
  assert.ok(starts.every(({when,offset,source}) =>
    when === starts[0].when && offset === .25 && source.loop && source.loopEnd === 1));
  assert.equal(ramps.length,8);
  assert.ok(ramps.every(time => time === ctx.currentTime + .005));
  audio.seek(18000);
  assert.equal(starts.length,8);
  assert.ok(starts.slice(4).every(({when,offset}) => when === starts[4].when && offset === .375));
  variants[1].mix = file('new');
  await audio.load(manifest);
  assert.deepEqual(requests,['A','score','B','new']);
  assert.equal(audio.state().frame,18000);
  assert.deepEqual(audio.state().soloed,['score']);
});

test('diagnostics resolve dotted profile keys for stems and mix', async () => {
  const {diagnosticEntry} = await import('../../../tide/review/static/app.js');
  const entries = {'A.score': {frames: 48000}, 'B.mix': {frames: 96000}};
  assert.equal(diagnosticEntry({entries}, 'A', 'score'), entries['A.score']);
  assert.equal(diagnosticEntry({entries}, 'B', 'mix'), entries['B.mix']);
  assert.equal(diagnosticEntry({entries}, 'B', 'score'), undefined);
  assert.equal(diagnosticEntry(null, 'A', 'mix'), undefined);
});
