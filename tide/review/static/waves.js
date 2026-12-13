// Reduce stereo channels into a static min/max envelope per canvas pixel.
export function columns(samples, width) {
  const step = samples.length / width;
  return Array.from({length: width}, (_, x) => {
    const start = Math.floor(x * step);
    const end = Math.floor((x + 1) * samples.length / width);
    let low = samples[start], high = low;
    for (let i = start + 1; i < end; i++) {
      low = Math.min(low, samples[i]);
      high = Math.max(high, samples[i]);
    }
    return [low, high];
  });
}

export function draw(canvas, channels, frames, loop, markers, notes) {
  const ctx = canvas.getContext('2d');
  const w = canvas.width = Math.round(canvas.clientWidth * devicePixelRatio);
  const h = canvas.height = Math.round(canvas.clientHeight * devicePixelRatio);
  const x = frame => frame * w / frames;
  if (loop) {
    ctx.fillStyle = '#303f59';
    ctx.fillRect(x(loop[0]), 0, x(loop[1]-loop[0]), h);
  }
  ctx.fillStyle = '#5ee0bb';
  for (const channel of channels) {
    columns(channel, w).forEach(([low, high], i) => {
      ctx.fillRect(i, (1-high)*h/2, 1, Math.max(1, (high-low)*h/2));
    });
  }
  ctx.fillStyle = '#ffb974';
  for (const {frame} of markers) ctx.fillRect(x(frame), 0, devicePixelRatio, h);
  ctx.fillStyle = '#bca3ff';
  for (const {frame} of notes) ctx.fillRect(x(frame)-devicePixelRatio, h*.72, 2*devicePixelRatio, h*.28);
}
