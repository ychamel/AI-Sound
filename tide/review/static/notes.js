// Serialize edits and replay the intended change over the latest server rows.
import {RATE} from './clock.js';

export function notesClient(request = fetch) {
  let snapshot;
  let pending = Promise.resolve();
  async function read(response) {
    const body = await response.json();
    if (!response.ok) throw new Error(body.error?.message || 'Cannot read listening notes');
    snapshot = body;
    return body.notes;
  }
  async function load() {
    return read(await request('/api/notes'));
  }
  async function save(change) {
    if (!snapshot) await load();
    for (let attempt = 0; attempt < 3; attempt++) {
      const response = await request('/api/notes', {
        method: 'PUT',
        headers: {'Content-Type':'application/json'},
        body: JSON.stringify({base_revision: snapshot.revision, notes: change(snapshot.notes)})
      });
      if (response.status !== 409) return read(response);
      await load();
    }
    throw new Error('Notes changed again. Please retry your edit.');
  }
  function update(change) {
    const result = pending.then(() => save(change));
    pending = result.catch(() => {});
    return result;
  }
  return {load, update};
}

export function button(text, label, action) {
  const el = document.createElement('button');
  el.type = 'button';
  el.textContent = text;
  el.ariaLabel = label;
  el.onclick = action;
  return el;
}

const kinds = {listener:'listener', critique:'critique (model)'};

function menu(label, values, value) {
  const el = document.createElement('select');
  el.ariaLabel = label;
  for (const [key, text] of Object.entries(values)) el.add(new Option(text, key));
  el.value = value;
  return el;
}

function patch(row, fields) {
  const updated = {...row, ...fields};
  if (!updated.layer || updated.layer === 'mix') delete updated.layer;
  if (updated.layer !== row.layer) delete updated.audio_sha256;
  return updated;
}

// Keep selection and unsaved text independent of transport redraws.
export function cueSheet(controller, redraw, report) {
  const client = notesClient();
  const list = document.querySelector('#notes');
  const bulk = document.querySelector('#bulk');
  const selected = new Set();
  let rows = [], scenes = [], layers = {}, draft;

  async function commit(change) {
    try {
      rows = await client.update(change);
      selected.clear();
      draft = null;
      render();
      redraw();
    } catch (error) {
      report(error);
      throw error;
    }
  }

  function selection() {
    bulk.replaceChildren();
    if (!selected.size) return;
    const ids = new Set(selected);
    for (const [field, options] of Object.entries({kind:kinds, layer:layers})) {
      const picker = menu('Set ' + field, {'':'Set ' + field, ...options}, '');
      picker.onchange = () => {
        if (picker.value) commit(all => all.map(row =>
          ids.has(row.id) ? patch(row, {[field]:picker.value}) : row)).catch(report);
      };
      bulk.append(picker);
    }
    bulk.append(button('Delete (' + ids.size + ')', 'Delete selected notes', () =>
      commit(all => all.filter(row => !ids.has(row.id))).catch(report)));
  }

  function edit(row) {
    draft = document.createElement('form');
    const text = document.createElement('textarea');
    text.ariaLabel = 'Note text';
    text.required = true;
    text.value = row.text;
    const layer = menu('Note layer', layers, row.layer || 'mix');
    const kind = menu('Note kind', kinds, row.kind);
    const save = button('Save','Save note', null);
    save.type = 'submit';
    save.className = 'save';
    draft.onsubmit = event => {
      event.preventDefault();
      if (!text.value.trim()) return text.focus();
      const fields = {text:text.value.trim(), layer:layer.value, kind:kind.value};
      save.disabled = true;
      commit(all => row.id ? all.map(item => item.id === row.id ? patch(item, fields) : item)
        : [...all, patch(row, fields)]).catch(() => { save.disabled = false; });
    };
    draft.dataset.id = row.id || '';
    draft.append(stamp(row), text, layer, kind, save, button('Cancel','Cancel edit', () => {
      draft = null;
      render();
    }));
    render();
    text.focus();
  }

  function stamp(row) {
    const tag = document.createElement('small');
    tag.textContent = (row.frame/RATE).toFixed(3) + ' s · ' +
      (row.id || row.kind ? [row.profile, row.layer || 'mix', kinds[row.kind]].join(' · ') : 'Scene');
    return tag;
  }

  function render() {
    document.querySelector('#count').textContent = rows.length;
    list.replaceChildren();
    if (draft && !draft.dataset.id) list.append(draft);
    for (const row of [...scenes, ...rows].sort((a,b) => a.frame-b.frame)) {
      if (draft && row.id && draft.dataset.id === row.id) {
        list.append(draft);
        continue;
      }
      const line = document.createElement('div');
      line.className = row.id ? 'note' : 'note scene';
      const label = row.text ?? row.label;
      const jump = button(label, 'Jump to ' + label, () => controller.seek(row.frame));
      jump.className = 'jump';
      jump.prepend(stamp(row));
      line.append(jump);
      if (row.id) {
        const check = document.createElement('input');
        check.type = 'checkbox';
        check.ariaLabel = 'Select ' + label;
        check.checked = selected.has(row.id);
        check.onchange = () => {
          if (check.checked) selected.add(row.id);
          else selected.delete(row.id);
          selection();
        };
        line.prepend(check);
        line.append(button('✎','Edit ' + label, () => edit(row)));
      }
      line.append(button('In','Loop start at ' + label, () => controller.bound(0,row.frame)),
        button('Out','Loop end at ' + label, () => controller.bound(1,row.frame)));
      list.append(line);
    }
    selection();
  }

  return {
    rows: () => rows,
    async load() { rows = await client.load(); render(); },
    configure(manifest) {
      layers = Object.fromEntries(['mix', ...manifest.layer_order].map(key => [key,key]));
      scenes = manifest.markers;
      render();
    },
    add(text) {
      const {frame, variant} = controller.state();
      const row = {frame, profile:variant, text:text ?? '', author:'listener', kind:'listener'};
      if (text === undefined) return edit(row);
      return commit(all => [...all,row]);
    }
  };
}
