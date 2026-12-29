/* One of the patcher's helpers: it is given what the pieces of work share, once, and then one piece at a time
   (BcPatch.job in bcpatch.js). */
importScripts('sound_board.js', 'sound_resample.js', 'sound_make.js', 'bcpatch.js');
let shared = null;
onmessage = (ev) => {
  const m = ev.data;
  try {
    if (m.type === 'init') { shared = m.shared; postMessage({ result: true }); return; }
    const result = BcPatch.job(shared, m.kind, m.job), transfer = [];
    if (Array.isArray(result)) result.forEach((r) => transfer.push(r.buffer)); else transfer.push(result.buffer);
    postMessage({ result }, transfer);
  } catch (e) { postMessage({ error: e && e.message ? e.message : String(e) }); }
};
