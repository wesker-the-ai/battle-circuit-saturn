/* The disc's sound from the sound board's output, with whole numbers only: the same bytes as tools/sound_exact.py
 * (numpy int64 there, doubles holding exact integers here; every division is a floor, and no product passes 2^53).
 *
 *   soundRender(board files, orders, seconds, boot, mode) -> Int32Array (mono) or Int16Array (stereo), 312500/13 Hz
 *                                 orders: [[packet as 30 hex digits, seconds after the first], ...]
 *   soundClip(mono, op, proto)    -> Int8Array   one effect clip; op: an entry of the patch's sound.clips,
 *                                                proto: the filter's curve (the patch's clip_filter, Int16Array)
 *   soundTrack(pcm44, t, tracks, knee) -> Uint8Array  one CD track (whole sectors, without its pregap)
 */
'use strict';
const SM_SRC_N = 312500, SM_SRC_D = 13, SM_ZEROS = 14, SM_PER_ZERO = 64;
function smDiv(a, b) {            // floor(a / b) for whole numbers below 2^53, b > 0
  let q = Math.floor(a / b); const r = a - q * b;
  if (r < 0) q--; else if (r >= b) q++;
  return q;
}
function smGcd(a, b) { while (b) { const t = a % b; a = b; b = t; } return a; }
function smHex(text) { const b = new Uint8Array(text.length / 2); for (let i = 0; i < b.length; i++) b[i] = parseInt(text.substr(2 * i, 2), 16); return b; }
function soundRender(files, orders, seconds, boot, mode) {
  const board = soundBoard(files.program, files.samples, files.dsp);
  board.run(boot); board.send(smHex(orders[0][0])); board.record(mode);
  if (orders.length > 1) { board.run(orders[1][1]); board.send(smHex(orders[1][0])); board.run(seconds - orders[1][1]); }
  else board.run(seconds);
  return board.take();
}
function smStep(word) {           // board samples per SCSP sample at that rate word, as a fraction
  let octave = (word >> 11) & 15; if (octave > 7) octave -= 16;
  let num = SM_SRC_N * 1024, den = SM_SRC_D * 44100 * (1024 + (word & 1023));
  if (octave < 0) num *= Math.pow(2, -octave); else den *= Math.pow(2, octave);
  const g = smGcd(num, den);
  return [num / g, den / g];
}
function smResample(m, word, count, cut, proto) {     // cut: [q, half] for that word (the patch's sound.cut)
  const [num, den] = smStep(word), q = cut[0], half = cut[1], n = m.length, out = new Float64Array(count), top = SM_ZEROS * SM_PER_ZERO;
  for (let k = 0; k < count; k++) {
    const pos = k * num, base = smDiv(pos, den), frac = smDiv((pos - base * den) * 4096, den);
    let acc = 0, total = 0;
    for (let j = 1 - half; j <= half; j++) {
      let t = frac - j * 4096; if (t < 0) t = -t; t *= q;
      let at = Math.floor(t / 4194304); if (at > top) at = top;
      const f = Math.floor(t / 16384) % 256, c = Math.floor((proto[at] * (256 - f) + proto[at + 1] * f) / 256), i = base + j;
      total += c;
      if (i >= 0 && i < n) acc += m[i] * c;
    }
    out[k] = smDiv(acc, total);
  }
  return out;
}
function soundClip(mono, op, cut, proto) {
  const n = op.length, b = op.begin, f = op.fade, m = new Float64Array(n);
  for (let i = 0; i < n; i++) m[i] = b + i < mono.length ? mono[b + i] : 0;
  if (f > 1) for (let i = 0; i < f; i++) m[n - f + i] = smDiv(m[n - f + i] * (f - 1 - i), f - 1);
  const r = smResample(m, op.word, op.count, cut, proto), out = new Int8Array(op.count + (op.count & 1));
  for (let k = 0; k < op.count; k++) { const y = Math.floor((r[k] * op.mul + 32768) / 65536); out[k] = y < -128 ? -128 : y > 127 ? 127 : y; }
  return out;
}
function soundTrack(pcm44, t, tracks, knee) {
  const frames = t.frames, fade = t.fade, bytes = frames * 4, out = new Uint8Array(bytes + (2352 - bytes % 2352) % 2352);
  if (pcm44.length < frames * 2) throw new Error('track ' + t.track + ': the board gave too few samples');
  const view = new DataView(out.buffer), KNEE = tracks.knee, STEP = tracks.knee_step;
  for (let i = 0; i < frames; i++) {
    for (let ch = 0; ch < 2; ch++) {
      let y = pcm44[2 * i + ch] * tracks.gain; const size = y < 0 ? -y : y;
      if (size > KNEE) {
        const e = size - KNEE, at = Math.floor(e / STEP), f = e % STEP, bent = KNEE + Math.floor((knee[at] * (STEP - f) + knee[at + 1] * f) / STEP);
        y = y < 0 ? -bent : bent;
      }
      if (fade > 1 && i >= frames - fade) y = smDiv(y * (fade - 1 - (i - (frames - fade))), fade - 1);
      view.setInt16(4 * i + 2 * ch, y, true);
    }
  }
  return out;
}
if (typeof module !== 'undefined') module.exports = { soundRender, soundClip, soundTrack, smStep };
