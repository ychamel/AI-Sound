// Verify persisted listening notes and phone viewport geometry on a fresh load.
await window.tideReview.ready;
const {notes} = await (await fetch('/api/notes')).json();
const rows = document.querySelectorAll('#notes .note:not(.scene) .jump');
if (notes.length !== 1 || rows.length !== 1 || !rows[0].textContent.includes(notes[0].text)) {
  throw new Error('Saved note missing from API or listening notes list');
}
const width = document.documentElement.scrollWidth;
const bar = document.querySelector('footer').getBoundingClientRect();
if (innerWidth !== 390 || innerHeight !== 844 || width > innerWidth ||
    !bar.width || !bar.height || bar.top < 0 || bar.bottom > innerHeight ||
    bar.left < 0 || bar.right > innerWidth) {
  throw new Error('Phone layout overflow: ' + JSON.stringify({width, bar}));
}
return {note: notes[0], revision: window.tideReview.state().revision,
  width, top: bar.top, bottom: bar.bottom};
