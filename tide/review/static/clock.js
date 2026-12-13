// Derive transport position from a single Web Audio time anchor.
export const RATE = 48000;

export function frameAt(state, time) {
  const {startFrame, startCtxTime, loop, frames, playing} = state;
  let frame = startFrame;
  if (playing) frame += Math.round(Math.max(0, time - startCtxTime) * RATE);
  if (loop && frame >= loop[1]) {
    const [a,b] = loop;
    frame = a + (frame - a) % (b - a);
  }
  return {frame: Math.min(frame, frames), playing: playing && frame < frames};
}

export function seek(state, frame, time) {
  return {...state, startCtxTime: time, startFrame: Math.max(0, Math.min(state.frames, Math.round(frame)))};
}

export function setLoop(state, loop, time) {
  const position = frameAt(state, time);
  return {...seek(state, position.frame, time), playing: position.playing, loop};
}
