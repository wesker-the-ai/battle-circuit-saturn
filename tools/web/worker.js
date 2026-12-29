/* The patcher's worker: runs the core (bcpatch.js) off the page's thread, and shares the long pieces of work (the
   graphics packs, the sounds, the music tracks) among a few more workers (jobs.js) when the browser allows it.
   Files are written by the page: each write waits for the page's acknowledgement, so memory stays small whatever
   the disk's speed. */
importScripts('sound_board.js', 'sound_resample.js', 'sound_make.js', 'bcpatch.js');
let pending = null;
function makePool(count) {
  const workers = [];
  try { for (let i = 0; i < count; i++) workers.push(new Worker('jobs.js')); } catch (e) { workers.forEach((w) => w.terminate()); return null; }
  const call = (w, msg) => new Promise((res, rej) => { w.onmessage = (ev) => (ev.data.error ? rej(new Error(ev.data.error)) : res(ev.data.result)); w.onerror = (e) => rej(new Error(e.message || 'a worker stopped')); w.postMessage(msg); });
  return {
    size: count,
    init: (shared) => Promise.all(workers.map((w) => call(w, { type: 'init', shared }))),
    map: async (kind, jobs, each) => {
      let next = 0, chain = Promise.resolve(), failed = null;
      const loop = async (w) => {
        while (next < jobs.length && !failed) {
          const i = next++, result = await call(w, { type: 'job', kind, job: jobs[i] });
          chain = chain.then(() => each(i, result)); await chain;
        }
      };
      await Promise.all(workers.map((w) => loop(w).catch((e) => { failed = failed || e; })));
      if (failed) throw failed;
    },
    close: () => workers.forEach((w) => w.terminate())
  };
}
onmessage = async (ev) => {
  const m = ev.data;
  if (m.type === 'ack') { const p = pending; pending = null; if (p) p(); return; }
  if (m.type !== 'start') return;
  const ask = (msg, transfer) => new Promise((res) => { pending = res; postMessage(msg, transfer || []); });
  const sink = {
    open: async (name, size, crc) => {
      await ask({ type: 'open', name, size, crc });
      return { write: (u8) => { const c = u8.slice(); return ask({ type: 'write', data: c }, [c.buffer]); },
               close: () => ask({ type: 'close' }) };
    }
  };
  const inflateRaw = async (u8) => new Uint8Array(await new Response(new Blob([u8]).stream().pipeThrough(new DecompressionStream('deflate-raw'))).arrayBuffer());
  const threads = Math.max(1, Math.min(8, (m.threads || (self.navigator && navigator.hardwareConcurrency) || 2) - 1));
  const pool = threads > 1 ? makePool(threads) : null;
  try {
    postMessage({ type: 'log', text: pool ? 'Working on ' + pool.size + ' threads.' : 'Working on one thread.' });
    const r = await BcPatch.run(m.patch, m.files, inflateRaw, sink, (t) => postMessage({ type: 'log', text: t }), (f, t) => postMessage({ type: 'progress', f, text: t }), pool);
    postMessage({ type: 'done', files: r.files, folder: r.folder });
  } catch (e) { postMessage({ type: 'error', text: e && e.message ? e.message : String(e) }); }
  if (pool) pool.close();
};
