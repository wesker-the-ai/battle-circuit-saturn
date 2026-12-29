/* Battle Circuit for Sega Saturn: the patcher's core. It builds the Saturn disc from the patch (tools/mkpatch.py) and the
 * user's own ROM sets, with whole numbers only, so every browser gives the same bytes; each file is checked against
 * the CRC-32 the patch gives for it.
 *
 *   BcPatch.run(patchBytes, zipFiles, inflateRaw, sink, log, progress, pool) -> { folder, files, regions }
 *     zipFiles    File objects (batcir.zip, qsound_hle.zip, and the regional sets if the user has them)
 *     inflateRaw  async (Uint8Array) -> Uint8Array, raw DEFLATE
 *     sink        { open: async (name, size, crc32hex) -> { write: async (Uint8Array), close: async () } }
 *     pool        optional { init: async (data), map: async (kind, jobs, each) }: runs BcPatch.job on other threads
 *   BcPatch.job(shared, kind, job) -> result      one graphics pack, one sound's clips or one music track
 * Needs sound_board.js, sound_resample.js and sound_make.js loaded before it.
 *
 * The CPS-2 decryption follows MAME's (src/mame/capcom/cps2crypt.cpp, BSD-3-Clause; Paul Leaman, Andreas Naive,
 * Nicola Salmoria, Charles MacDonald; the algorithm was found by Andreas Naive): see NOTICE.
 */
'use strict';
const BcPatch = (() => {
  const CRC = new Uint32Array(256);
  for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; CRC[n] = c >>> 0; }
  function crc32(bytes, start) { let c = start === undefined ? 0xffffffff : start; for (let i = 0; i < bytes.length; i++) c = CRC[(c ^ bytes[i]) & 0xff] ^ (c >>> 8); return c; }
  const hex8 = (c) => ((c ^ 0xffffffff) >>> 0).toString(16).padStart(8, '0');
  const crcOf = (bytes) => hex8(crc32(bytes));
  const u16 = (b, o) => b[o] | (b[o + 1] << 8), u32 = (b, o) => (b[o] | (b[o + 1] << 8) | (b[o + 2] << 16) | (b[o + 3] << 24)) >>> 0;
  const be32 = (b, o) => ((b[o] << 24) | (b[o + 1] << 16) | (b[o + 2] << 8) | b[o + 3]) >>> 0;
  const SECTOR = 2048;

  /* ---------------- the patch ---------------- */
  function parseHead(patch) {
    if (patch.length < 8 || patch[0] !== 0x42 || patch[1] !== 0x43 || patch[2] !== 0x53 || patch[3] !== 0x50) throw new Error('This is not the patch file.');
    const n = u32(patch, 4);
    return { man: JSON.parse(new TextDecoder().decode(patch.subarray(8, 8 + n))), body: patch.subarray(8 + n) };
  }

  /* ---------------- the ROM sets: any zip, files found by CRC-32 whatever their names ---------------- */
  async function readZips(files, man, inflateRaw, log) {
    const wanted = new Map(), found = new Map();
    for (const g of Object.keys(man.roms)) for (const r of man.roms[g]) wanted.set(r.crc32, r);
    for (const file of files) {
      const z = new Uint8Array(await file.arrayBuffer()); let end = -1;
      for (let o = z.length - 22; o >= 0 && o > z.length - 66000; o--) if (u32(z, o) === 0x06054b50) { end = o; break; }
      if (end < 0) { log(file.name + ': not a zip file, skipped.'); continue; }
      let at = u32(z, end + 16), taken = 0; const count = u16(z, end + 10);
      for (let i = 0; i < count && u32(z, at) === 0x02014b50; i++) {
        const method = u16(z, at + 10), crc = u32(z, at + 16).toString(16).padStart(8, '0'), packed = u32(z, at + 20), size = u32(z, at + 24);
        const local = u32(z, at + 42), want = wanted.get(crc);
        if (want && want.size === size && !found.has(crc) && (method === 0 || method === 8)) {
          const start = local + 30 + u16(z, local + 26) + u16(z, local + 28), raw = z.subarray(start, start + packed);
          const data = method === 0 ? raw.slice() : await inflateRaw(raw);
          if (data.length === size && crcOf(data) === crc) { found.set(crc, data); taken++; }
        }
        at += 46 + u16(z, at + 28) + u16(z, at + 30) + u16(z, at + 32);
      }
      log(file.name + ': ' + taken + ' file' + (taken === 1 ? '' : 's') + ' used.');
    }
    return found;
  }
  function group(man, found, name) {
    const out = [], missing = [];
    for (const r of man.roms[name]) { const d = found.get(r.crc32); if (d) out.push(d); else missing.push(r.name); }
    return { files: out, missing };
  }

  /* ---------------- the 68000's program: the data view (the ROMs, each word's bytes swapped) and the code view ---------------- */
  function swapped(files) {
    let size = 0; for (const d of files) size += d.length;
    const out = new Uint8Array(size); let at = 0;
    for (const d of files) { for (let i = 0; i < d.length; i += 2) { out[at + i] = d[i + 1]; out[at + i + 1] = d[i]; } at += d.length; }
    return out;
  }
  const FN1_A = [10, 4, 6, 7, 2, 13, 15, 14], FN1_B = [0, 1, 3, 5, 8, 9, 11, 12], FN2_A = [6, 0, 2, 13, 1, 4, 14, 7], FN2_B = [3, 5, 9, 10, 8, 15, 12, 11];
  const FN1_TEXT = '0 2 2 0 1 0 1 1 3 2 0 3 0 3 1 2 1 1 1 2 1 3 2 2 2 3 3 2 1 1 1 2 2 2 0 0 3 1 3 1 1 1 3 0 0 1 0 0 1 2 2 1 2 3 2 2 2 3 1 3 2 0 1 3 3 4 5 6 -1 -1 3 6'
    + ' 3 0 2 2 2 1 1 1 1 2 1 0 0 0 2 3 2 3 1 3 0 0 0 2 1 2 2 3 0 3 3 3 0 1 3 2 3 3 3 1 1 1 1 2 0 1 2 1 3 2 3 1 1 3 2 2 2 3 1 3 2 3 0 0 0 1 2 4 7 -1 2 7'
    + ' 3 0 3 1 1 0 2 2 3 1 2 0 3 3 2 3 0 1 0 1 2 3 0 2 0 2 0 1 0 0 1 0 2 3 1 2 1 0 2 0 2 1 0 1 0 2 1 0 3 1 2 3 1 3 1 1 1 2 0 2 2 0 0 0 0 1 2 3 6 7 0 1'
    + ' 3 2 0 3 0 2 2 1 1 2 3 2 1 3 2 1 2 2 1 3 3 2 1 0 1 0 1 3 0 0 0 2 2 1 0 1 0 1 0 1 3 1 1 2 2 3 2 0 3 3 2 0 2 1 3 3 0 0 3 0 1 1 3 3 0 1 3 5 6 7 4 5'
    + ' 3 3 2 0 3 0 3 1 0 3 0 1 0 2 1 3 1 3 0 3 3 1 3 3 3 2 3 2 2 3 1 2 0 2 2 1 0 1 2 0 3 3 0 1 3 2 1 2 3 0 1 3 0 1 2 2 1 2 1 2 0 1 3 0 0 1 2 3 6 -1 1 6'
    + ' 1 2 3 2 1 3 0 1 1 0 2 0 0 2 3 2 3 3 0 1 2 2 1 0 1 0 1 2 3 2 1 3 2 2 2 0 1 0 2 3 2 1 2 1 2 1 0 3 0 1 2 3 1 2 1 3 2 0 3 2 3 0 2 0 2 4 5 6 7 -1 5 7'
    + ' 0 1 0 2 1 1 0 1 0 2 2 2 1 3 0 0 1 1 3 1 2 2 2 3 1 0 3 3 3 2 2 2 1 1 3 0 3 1 3 0 1 3 3 2 1 1 0 0 1 2 2 2 1 1 1 2 2 0 0 3 2 3 1 3 1 2 3 4 5 7 0 3'
    + ' 2 1 0 3 3 3 2 0 1 2 1 1 1 0 3 1 1 3 3 0 1 2 1 0 0 0 3 0 3 0 3 0 1 3 3 3 0 3 2 0 2 1 2 2 2 1 1 3 0 1 0 1 0 1 1 1 1 3 1 0 1 2 3 3 0 1 3 4 6 7 2 4'
    + ' 0 0 0 3 3 1 1 0 2 0 2 0 0 0 3 2 0 1 2 3 2 2 1 0 3 0 0 0 0 0 2 3 3 0 0 1 1 2 3 3 0 1 3 2 0 1 3 3 2 0 0 1 0 2 0 0 0 3 1 3 3 3 3 3 0 1 5 6 7 -1 0 5'
    + ' 2 3 2 3 0 2 3 0 2 2 3 0 3 2 0 2 1 0 2 3 1 1 1 0 0 1 0 2 1 2 2 1 3 0 2 1 2 3 3 0 3 2 3 1 0 2 1 0 1 2 2 3 0 2 1 3 1 3 0 2 1 1 1 3 2 3 4 6 7 -1 6 7'
    + ' 3 0 2 1 1 3 1 2 2 1 2 2 2 0 0 1 2 3 1 0 2 0 0 2 3 1 2 0 0 0 3 0 2 1 1 2 0 0 1 2 3 1 1 2 0 1 3 0 3 1 1 0 0 2 3 0 0 0 0 3 2 0 0 0 0 2 3 4 5 6 1 4'
    + ' 0 1 0 0 2 1 3 2 3 3 2 1 0 1 1 1 1 1 0 3 3 1 1 0 0 2 2 1 0 3 3 2 1 3 3 0 3 0 2 1 1 2 3 2 2 2 1 0 0 3 3 3 2 2 3 1 0 2 3 0 3 1 1 0 0 1 2 3 5 7 2 3'
    + ' 1 1 1 1 1 0 1 3 3 2 3 0 1 2 0 2 3 3 0 1 2 1 2 3 0 3 2 3 2 0 1 2 0 1 0 3 2 1 3 2 3 1 2 3 2 0 1 2 2 0 0 0 2 1 3 0 3 1 3 0 1 3 3 0 1 2 3 4 5 7 0 4'
    + ' 3 0 0 0 0 1 0 2 3 3 1 3 0 3 1 2 2 2 3 1 0 0 2 0 1 0 2 2 3 3 0 0 1 1 3 0 2 3 0 3 0 3 0 2 0 2 0 1 0 3 0 1 3 1 1 0 0 1 3 3 2 2 1 0 0 1 2 3 5 6 1 3'
    + ' 0 1 1 2 0 1 3 1 2 0 3 2 0 0 3 0 3 0 1 2 2 3 3 2 3 2 0 1 0 0 1 0 3 0 2 3 0 2 2 2 1 1 0 2 2 0 0 1 2 1 1 1 2 3 0 3 1 2 3 3 1 1 3 0 0 2 4 5 6 7 2 6'
    + ' 0 1 2 2 0 1 0 3 2 2 1 1 3 2 0 2 0 1 3 3 0 2 2 3 3 2 0 0 2 1 3 3 1 1 1 3 1 2 1 1 0 3 3 2 3 2 3 0 3 1 0 0 3 0 0 0 2 2 2 1 2 3 0 0 0 1 3 4 6 7 5 7';
  const FN2_TEXT = '2 0 2 0 3 0 0 3 1 1 0 1 3 2 0 1 2 0 1 2 0 2 0 2 2 2 3 0 2 1 3 0 0 1 0 1 2 2 3 3 0 3 0 2 3 0 1 2 1 1 0 2 0 3 1 1 2 2 1 3 1 1 3 1 0 3 4 5 7 -1 6 7'
    + ' 1 1 0 3 0 2 0 1 3 0 2 0 1 1 0 0 1 3 2 2 0 2 2 2 2 0 1 3 3 3 1 1 1 3 1 3 2 2 2 2 2 2 0 1 0 1 1 2 3 1 1 2 0 3 3 3 2 2 3 1 1 1 3 0 1 2 3 4 6 -1 3 5'
    + ' 1 0 2 2 3 3 3 3 1 2 2 1 0 1 2 1 1 2 3 1 2 0 0 1 2 3 1 2 0 0 0 2 2 0 1 1 0 0 2 0 0 0 2 3 2 3 0 1 3 0 0 0 2 3 2 0 1 3 2 1 3 1 1 3 1 2 4 5 6 7 1 4'
    + ' 1 3 3 0 3 2 3 1 3 2 1 1 3 3 2 1 2 3 0 3 1 0 0 2 3 0 0 0 3 3 0 1 2 3 0 0 0 1 2 1 3 0 0 1 0 2 2 2 3 3 1 2 1 3 0 0 0 3 0 1 3 2 2 0 0 2 3 5 6 7 0 2'
    + ' 3 1 3 0 3 0 3 1 3 0 0 1 1 3 0 3 1 1 0 1 2 3 2 3 3 1 2 2 2 0 2 3 2 2 2 1 1 3 3 0 3 1 2 1 1 1 0 2 0 3 3 0 0 2 0 0 1 1 2 1 2 1 1 0 0 2 4 6 -1 -1 4 6'
    + ' 0 3 0 3 3 2 1 2 3 1 1 1 2 0 2 3 0 3 1 2 2 1 3 3 3 2 1 2 2 0 1 0 2 3 0 1 2 0 1 1 2 0 2 1 2 0 2 3 3 1 0 2 3 3 0 3 1 1 3 0 0 1 2 0 1 3 4 5 6 7 0 3'
    + ' 0 0 2 1 3 2 1 0 1 2 2 2 1 1 0 3 1 2 2 3 2 1 1 0 3 0 0 1 1 2 3 1 3 3 2 2 1 0 1 1 1 2 0 1 2 3 0 3 3 0 3 2 2 0 2 2 1 2 3 2 1 0 2 1 0 1 3 4 5 7 1 7'
    + ' 0 2 1 2 0 2 2 0 1 3 2 0 3 2 3 0 3 3 2 3 1 2 3 1 2 2 0 0 2 2 1 2 2 3 3 3 1 1 0 0 0 3 2 0 3 2 3 1 1 1 1 0 1 0 1 3 0 0 1 2 2 3 2 0 1 2 3 5 6 7 2 5'
    + ' 2 1 2 1 2 3 1 3 2 2 1 3 3 0 0 1 0 2 0 3 3 1 0 0 1 1 0 2 3 2 1 2 1 1 2 1 1 3 2 2 0 2 2 3 3 3 2 0 0 0 0 0 3 3 3 0 1 2 1 0 2 3 3 1 2 3 4 6 -1 -1 3 5'
    + ' 3 2 3 3 1 0 3 0 2 0 1 1 1 0 3 0 3 1 3 1 0 1 2 3 2 2 3 2 0 1 1 2 3 0 0 2 1 0 0 2 2 0 1 0 0 2 0 0 1 3 1 3 2 0 3 3 1 0 2 2 2 3 0 0 0 1 3 5 7 -1 0 2'
    + ' 2 2 1 0 2 3 3 0 0 0 1 3 1 2 3 2 2 3 1 3 0 3 0 3 3 2 2 1 0 0 0 2 1 2 2 2 0 0 1 2 0 1 3 0 2 3 2 1 3 2 2 2 3 1 3 0 2 0 2 1 0 3 3 1 0 1 2 3 5 7 1 6'
    + ' 1 2 3 2 0 2 1 3 3 1 0 1 1 2 2 0 0 1 1 1 2 1 1 2 0 1 3 3 1 1 1 2 3 3 1 0 2 1 1 1 2 1 0 0 2 2 3 2 3 2 2 0 2 2 3 3 0 2 3 0 2 2 1 1 0 2 4 5 6 7 4 7'
    + ' 2 0 1 1 2 1 3 3 1 1 1 2 0 1 0 2 0 1 2 0 2 3 0 2 3 3 2 2 3 2 0 1 3 0 2 0 2 3 1 3 2 0 0 1 1 2 3 1 1 1 0 1 2 0 3 3 1 1 1 3 3 1 1 0 0 1 3 6 7 -1 0 3'
    + ' 1 2 2 1 0 3 3 1 0 2 2 2 1 0 1 0 1 1 0 1 0 2 1 0 2 1 0 2 3 2 3 3 2 2 1 2 2 3 1 3 3 3 0 1 0 1 3 0 0 0 1 2 0 3 3 2 3 2 1 3 2 1 0 2 0 1 2 4 5 6 4 7'
    + ' 2 3 2 1 3 2 3 0 0 2 1 1 0 0 3 2 3 1 0 1 2 2 2 1 3 2 2 1 0 2 1 2 0 3 1 0 0 3 1 1 3 3 2 0 1 0 1 3 0 0 1 2 1 2 3 2 1 0 0 3 2 1 1 3 0 2 3 4 5 7 1 2'
    + ' 2 0 0 3 2 2 2 1 3 3 1 1 2 0 0 3 1 0 3 2 1 0 2 0 3 2 2 3 2 0 3 0 1 3 0 2 2 1 3 3 0 1 0 3 1 1 3 2 0 3 0 2 3 2 1 3 2 3 0 0 1 3 2 1 2 3 4 5 6 7 5 6';
  const KEY1_BITS = [33, 58, 49, 36, 0, 31, 22, 30, 3, 16, 5, 53, 10, 41, 23, 19, 27, 39, 43, 6, 34, 12, 61, 21, 48, 13, 32, 35, 6, 42, 43, 14, 21,
    41, 52, 25, 18, 47, 46, 37, 57, 53, 20, 8, 55, 54, 59, 60, 27, 33, 35, 18, 8, 15, 63, 1, 50, 44, 16, 46, 5, 4, 45, 51, 38, 25,
    13, 11, 62, 29, 48, 2, 59, 61, 62, 56, 51, 57, 54, 9, 24, 63, 22, 7, 26, 42, 45, 40, 23, 14, 2, 31, 52, 28, 44, 17];
  const KEY2_BITS = [34, 9, 32, 24, 44, 54, 38, 61, 47, 13, 28, 7, 29, 58, 18, 1, 20, 60, 15, 6, 11, 43, 39, 19, 63, 23, 16, 62, 54, 40, 31, 3, 56,
    61, 17, 25, 47, 38, 55, 57, 5, 4, 15, 42, 22, 7, 2, 19, 46, 37, 29, 39, 12, 30, 49, 57, 31, 41, 26, 27, 24, 36, 11, 63, 33, 16,
    56, 62, 48, 60, 59, 32, 12, 30, 53, 48, 10, 0, 50, 35, 3, 59, 14, 49, 51, 45, 44, 2, 21, 33, 55, 52, 23, 28, 8, 26];
  const SUBKEY_BITS = [5, 10, 14, 9, 4, 0, 15, 6, 1, 8, 3, 2, 12, 7, 13, 11, 5, 12, 7, 2, 13, 11, 9, 14, 4, 1, 6, 10, 8, 0, 15, 3,
    4, 10, 2, 0, 6, 9, 12, 1, 11, 7, 15, 8, 13, 5, 14, 3, 14, 11, 12, 7, 4, 5, 2, 10, 1, 15, 0, 9, 8, 6, 13, 3];
  const KEY1_EXTRA = [[0, 1, 4], [0, 2, 5], [0, 8, 11], [1, 0, 5], [1, 8, 11], [2, 1, 5], [2, 8, 11]];
  const KEY2_EXTRA = [[0, 0, 5], [0, 6, 11], [1, 0, 5], [1, 1, 4], [2, 2, 5], [2, 3, 4], [2, 7, 11], [3, 1, 5]];
  function boxTables(text) {       // per round and box: what each input byte gives, and the output bits of each box value
    const n = text.trim().split(/\s+/).map(Number), out = [];
    if (n.length !== 16 * 72) throw new Error('bad tables');
    for (let r = 0; r < 4; r++) {
      const row = [];
      for (let b = 0; b < 4; b++) {
        const o = (r * 4 + b) * 72, look = new Uint8Array(256), put = new Uint16Array(64);
        for (let v = 0; v < 256; v++) { let x = 0; for (let i = 0; i < 6; i++) { const p = n[o + 64 + i]; if (p >= 0) x |= ((v >> p) & 1) << i; } look[v] = x; }
        for (let v = 0; v < 64; v++) put[v] = ((n[o + v] & 1) << n[o + 70]) | (((n[o + v] >> 1) & 1) << n[o + 71]);
        row.push([look, put]);
      }
      out.push(row);
    }
    return out;
  }
  function fn(value, row, key) { let out = 0; for (let b = 0; b < 4; b++) out |= row[b][1][row[b][0][value] ^ ((key >>> (6 * b)) & 0x3f)]; return out; }
  function feistel(value, A, B, t, k0, k1, k2, k3) {
    let left = 0, right = 0, out = 0;
    for (let i = 0; i < 8; i++) { left |= ((value >> B[i]) & 1) << i; right |= ((value >> A[i]) & 1) << i; }
    left ^= fn(right, t[0], k0); right ^= fn(left, t[1], k1); left ^= fn(right, t[2], k2); right ^= fn(left, t[3], k3);
    for (let i = 0; i < 8; i++) out |= (((left >> i) & 1) << A[i]) | (((right >> i) & 1) << B[i]);
    return out;
  }
  function expand(bits, lo, hi) {  // 96 bits in four of 24, each one bit of the two 32-bit numbers
    const out = [0, 0, 0, 0];
    for (let i = 0; i < bits.length; i++) { const b = bits[i]; out[(i / 24) | 0] |= (((b < 32 ? lo : hi) >>> (b % 32)) & 1) << (i % 24); }
    return out;
  }
  function decrypt(data, key) {
    if (key.length !== 20) throw new Error('The key file is not 20 bytes long.');
    const decoded = new Array(10).fill(0);
    for (let b = 0; b < 160; b++) { const bit = (317 - b) % 160; if ((key[bit >> 3] >> ((bit ^ 7) % 8)) & 1) decoded[b >> 4] |= 0x8000 >> (b % 16); }
    const m0 = ((decoded[0] << 16) | decoded[1]) >>> 0, m1 = ((decoded[2] << 16) | decoded[3]) >>> 0;
    let lower = 0, upper = (((~decoded[9] & 0x3ff) << 14) | 0x3fff) + 1;
    if (decoded[9] === 0xffff) { lower = 0xff0000; upper = 0xffffff; }
    const t1 = boxTables(FN1_TEXT), t2 = boxTables(FN2_TEXT), key1 = expand(KEY1_BITS, m0, m1);
    for (const [k, src, dst] of KEY1_EXTRA) key1[k] ^= ((key1[k] >> src) & 1) << dst;
    const keys = new Int32Array(4 * 0x10000);
    for (let a = 0; a < 0x10000; a++) {
      const seed = feistel(a, FN1_A, FN1_B, t1, key1[0], key1[1], key1[2], key1[3]);
      let s0 = 0, s1 = 0;
      for (let i = 0; i < 32; i++) { s0 |= ((seed >> SUBKEY_BITS[i]) & 1) << i; s1 |= ((seed >> SUBKEY_BITS[32 + i]) & 1) << i; }
      const key2 = expand(KEY2_BITS, (s0 ^ m0) >>> 0, (s1 ^ m1) >>> 0);
      for (const [k, src, dst] of KEY2_EXTRA) key2[k] ^= ((key2[k] >> src) & 1) << dst;
      keys[4 * a] = key2[0]; keys[4 * a + 1] = key2[1]; keys[4 * a + 2] = key2[2]; keys[4 * a + 3] = key2[3];
    }
    const out = new Uint8Array(data.length), words = data.length >> 1, first = lower >> 1, last = upper >> 1;
    for (let at = 0; at < words; at++) {
      let w = (data[2 * at] << 8) | data[2 * at + 1];
      if (at >= first && at <= last) { const k = 4 * (at & 0xffff); w = feistel(w, FN2_A, FN2_B, t2, keys[k], keys[k + 1], keys[k + 2], keys[k + 3]); }
      out[2 * at] = w >> 8; out[2 * at + 1] = w & 255;
    }
    return out;
  }
  function program(man, found, game) {         // -> { data, code }
    const g = group(man, found, game), common = group(man, found, 'program');
    if (g.missing.length || common.missing.length) return null;
    const data = swapped(g.files.slice(0, 4).concat(common.files));
    return { data, code: decrypt(data, g.files[4]) };
  }

  /* ---------------- the graphics ROMs as MAME's "gfx" region, then every group of four bytes (four planes of eight
     pixels) as four bytes of Saturn (half a byte a pixel): every tile of the disc is a piece of this ---------------- */
  function graphics(files) {
    const out = new Uint8Array(0x1000000), tmp = new Uint8Array(0x80000);
    for (let lane = 0; lane < 4; lane++) { const d = files[lane]; for (let i = 0; i < 0x200000; i++) { out[2 * lane + 8 * i] = d[2 * i]; out[2 * lane + 1 + 8 * i] = d[2 * i + 1]; } }
    // CPS-2's shuffle (MAME, cps2.cpp, unshuffle): in 2 MiB pieces and in units of 8 bytes, from small blocks to big ones,
    // the second and third quarters of each block change places
    for (let size = 4; size <= 0x40000; size *= 2) {
      const quarter = (size / 4) * 8, block = size * 8;
      for (let base = 0; base < out.length; base += block) {
        const a = base + quarter, b = base + 2 * quarter;
        tmp.set(out.subarray(a, a + quarter)); out.copyWithin(a, b, b + quarter); out.set(tmp.subarray(0, quarter), b);
      }
    }
    const spread = new Uint32Array(256), swap = new Uint8Array(256);
    for (let v = 0; v < 256; v++) {
      let s = 0; for (let j = 0; j < 8; j++) s |= ((v >> (7 - j)) & 1) << (28 - 4 * j); spread[v] = s >>> 0;
      const hi = v >> 4, lo = v & 15, t = (x) => (x === 0 ? 15 : x === 15 ? 0 : x); swap[v] = (t(hi) << 4) | t(lo);
    }
    for (let o = 0; o < out.length; o += 4) {
      const v = (spread[out[o]] | (spread[out[o + 1]] << 1) | (spread[out[o + 2]] << 2) | (spread[out[o + 3]] << 3)) >>> 0;
      out[o] = swap[v >>> 24]; out[o + 1] = swap[(v >>> 16) & 255]; out[o + 2] = swap[(v >>> 8) & 255]; out[o + 3] = swap[v & 255];
    }
    return out;
  }

  /* ---------------- the graphics packs: tools/patch_packs.py and tools/host/bc_lzpack.c ---------------- */
  const BCU_WINDOW = 0x6000, BCU_NEAR = 128, BCU_LITERALS = 270, BCU_COPY_NEAR = 273, BCU_COPY_FAR = 274, MIN_NEAR = 3, MIN_FAR = 4, DEPTH = 2048;
  function lzpack(d) {
    const n = d.length, NONE = 0xffffffff, head = new Uint32Array(65536).fill(NONE), prev = new Uint32Array(n + 1), cost = new Uint32Array(n + 1);
    const cl = new Uint16Array(n + 1), co = new Uint16Array(n + 1);
    for (let i = 0; i < n; i++) {
      if (i + 2 >= n) { prev[i] = NONE; continue; }
      const h = ((d[i] << 8) ^ (d[i + 1] << 4) ^ d[i + 2] ^ (d[i + 2] << 9)) & 0xffff;
      prev[i] = head[h]; head[h] = i;
    }
    cost[n] = 0;
    for (let i = n - 1; i >= 0; i--) {
      let best = MIN_NEAR - 1, p = prev[i], looked = 0, c = cost[i + 1] + 1, lenTake = 0, offTake = 0;
      const max = n - i < BCU_COPY_FAR ? n - i : BCU_COPY_FAR;
      while (p !== NONE && i - p < BCU_WINDOW && looked < DEPTH && best < max) {
        looked++;
        if (d[p + best] === d[i + best]) {
          let l = 0;
          while (l < max && d[p + l] === d[i + l]) l++;
          if (l > best) {
            const off = i - p, near = off <= BCU_NEAR, top = near && l > BCU_COPY_NEAR ? BCU_COPY_NEAR : l;
            for (let len = best + 1; len <= top; len++) {
              if (!near && len < MIN_FAR) continue;
              const cc = cost[i + len] + (near ? 2 : 3) + (len - (near ? MIN_NEAR : MIN_FAR) >= 15 ? 1 : 0);
              if (cc <= c) { c = cc; lenTake = len; offTake = off; }
            }
            best = l;
          }
        }
        p = prev[p];
      }
      cost[i] = c; cl[i] = lenTake; co[i] = offTake;
    }
    let out = new Uint8Array(Math.max(1 << 16, n >> 1)), o = 0;
    const put = (b) => { if (o === out.length) { const more = new Uint8Array(out.length * 2); more.set(out); out = more; } out[o++] = b; };
    const emit = (from, lits, off, len) => {
      while (lits > BCU_LITERALS) {
        put(0xf0); put(BCU_LITERALS - 15);
        for (let i = 0; i < BCU_LITERALS; i++) put(d[from + i]);
        put(0); put(0); from += BCU_LITERALS; lits -= BCU_LITERALS;
      }
      if (!len && !lits) return;
      const m = len ? len - (off <= BCU_NEAR ? MIN_NEAR : MIN_FAR) : 0;
      put(((lits < 15 ? lits : 15) << 4) | (m < 15 ? m : 15));
      if (lits >= 15) put(lits - 15);
      for (let i = 0; i < lits; i++) put(d[from + i]);
      if (!len) return;
      if (off <= BCU_NEAR) put(0x80 | (off - 1)); else { put(off >> 8); put(off & 0xff); }
      if (m >= 15) put(m - 15);
    };
    let from = 0, i = 0;
    while (i < n) { if (!cl[i]) { i++; continue; } emit(from, i - from, co[i], cl[i]); i += cl[i]; from = i; }
    emit(from, n - from, 0, 0);
    return out.subarray(0, o);
  }
  function shopCells(G, shop) {      // the shop sign's cells, drawn from pieces of the game's own letters
    const width = 8 * shop.row, strip = new Uint8Array(16 * width), out = [];
    for (const [code, x, y] of shop.blits) {
      const at = 0x800000 + code * 64;
      for (let r = 0; r < 8; r++) for (let c = 0; c < 4; c++) { const v = G[at + r * 8 + c]; strip[(y + r) * width + x + 2 * c] = v >> 4; strip[(y + r) * width + x + 2 * c + 1] = v & 15; }
    }
    for (let half = 0; half < 2; half++) for (let n = 0; n < shop.row; n++) {
      const cell = new Uint8Array(32);
      for (let r = 0; r < 8; r++) for (let c = 0; c < 4; c++) { const p = (8 * half + r) * width + 8 * n + 2 * c; cell[r * 4 + c] = (strip[p] << 4) | strip[p + 1]; }
      out.push(cell);
    }
    return out;
  }
  function deltas(b) { const out = new Uint32Array(b.length >> 2); let v = 0; for (let i = 0; i < out.length; i++) { v = (v + be32(b, 4 * i)) >>> 0; out[i] = v; } return out; }
  function packPlain(G, shop, p, pool) {
    const f = p.f.map(([at, size]) => pool.subarray(at, at + size)), sizes = p.sizes;
    let total = 0; for (const s of sizes) total += s;
    const out = new Uint8Array(total); let o = 0;
    out.set(f[0], o); o += f[0].length; out.set(f[1], o); o += f[1].length;
    for (const k of deltas(f[2])) {
      if (k >= 0x80000000) { out.set(shop[k & 0xffff], o); o += 32; continue; }
      const at = 0x800000 + (k >>> 1) * 64 + (k & 1 ? 4 : 0);
      for (let y = 0; y < 8; y++) { out[o++] = G[at + y * 8]; out[o++] = G[at + y * 8 + 1]; out[o++] = G[at + y * 8 + 2]; out[o++] = G[at + y * 8 + 3]; }
    }
    for (const code of deltas(f[3])) {
      const base = 0x800000 + code * 128;
      for (let yb = 0; yb < 2; yb++) for (let xb = 0; xb < 2; xb++) for (let r = 0; r < 8; r++) { const s = base + (yb * 8 + r) * 8 + xb * 4; out[o++] = G[s]; out[o++] = G[s + 1]; out[o++] = G[s + 2]; out[o++] = G[s + 3]; }
    }
    const block = new Uint8Array(128);
    for (const n of deltas(f[4])) {
      const code = n >>> 4, quarter = (n >>> 2) & 3, how = n & 3, base = 0x800000 + code * 512, y0 = 16 * (quarter >> 1), x0 = 8 * (quarter & 1);
      for (let r = 0; r < 16; r++) for (let c = 0; c < 8; c++) {
        const sr = how & 2 ? 15 - r : r; let v = G[base + (y0 + sr) * 16 + x0 + (how & 1 ? 7 - c : c)];
        if (how & 1) v = ((v << 4) | (v >> 4)) & 255;
        block[r * 8 + c] = v;
      }
      for (let yb = 0; yb < 2; yb++) for (let xb = 0; xb < 2; xb++) for (let r = 0; r < 8; r++) { const s = (yb * 8 + r) * 8 + xb * 4; out[o++] = block[s]; out[o++] = block[s + 1]; out[o++] = block[s + 2]; out[o++] = block[s + 3]; }
    }
    for (const code of deltas(f[5])) { out.set(G.subarray(code * 128, code * 128 + 128), o); o += 128; }
    // the store: which tile has each number is in the objects table (bit 30; by owner, bits 17 to 19, then by code)
    const stored = []; let code = 0;
    for (let i = 0; i < f[1].length; i += 4) { const e = be32(f[1], i); code += e & 0x1ffff; if (e & 0x40000000) stored.push(((e >>> 17) & 7) * 0x20000 + code); }
    stored.sort((a, b) => a - b);
    for (let i = 0; i < f[6].length; i += 2) {
      const number = (f[6][i] << 8) | f[6][i + 1], at = (stored[number] % 0x20000) * 128, mask = o + 2; let w = o + 10;
      out[o] = f[6][i]; out[o + 1] = f[6][i + 1];
      for (let k = 0; k < 8; k++) out[mask + k] = 0;
      for (let k = 0; k < 64; k++) { const hi = G[at + 2 * k], lo = G[at + 2 * k + 1]; if (hi | lo) { out[mask + (k >> 3)] |= 0x80 >> (k & 7); out[w++] = hi; out[w++] = lo; } }
      o = w;
    }
    if (o !== total) throw new Error('A graphics pack does not match the patch. Please report this.');
    return out;
  }

  /* ---------------- REGION.BIN: tools/region_file.py ---------------- */
  function regionFile(man, present) {            // present: [{data, code}] of the European set and the regional ones given
    const r = man.region, GAP = 3, view = new Map(), runs = [], out = new Uint8Array(SECTOR), pick = (s, v) => (v ? s.code : s.data);
    for (const [a, v] of r.candidates) {
      if (!present.some((s) => pick(s, v)[a] !== pick(present[0], v)[a])) continue;
      view.set(a, v);
      const last = runs[runs.length - 1];
      if (last && a - (last[0] + last[1]) <= GAP) last[1] = a + 1 - last[0]; else runs.push([a, 1]);
    }
    out.set([0x42, 0x43, 0x52, 0x47, 0x30, 0x30, 0x30, 0x31, 0, 0, 0, present.length]);
    present.forEach((s, i) => { out[12 + i] = s.data[0xC0]; });
    let o = 16; const put32 = (v) => { out[o++] = v >>> 24; out[o++] = (v >>> 16) & 255; out[o++] = (v >>> 8) & 255; out[o++] = v & 255; };
    put32(runs.length); for (const [a, n] of runs) { put32(a); put32(n); }
    for (const s of present) for (const [a, n] of runs) for (let k = a; k < a + n; k++) {
      if (view.has(k)) out[o++] = pick(s, view.get(k))[k];
      else { const [kind, value] = r.image[String(k)]; out[o++] = kind === 0 ? value : kind === 1 ? present[0].data[k] : present[0].code[k]; }
      if (o > SECTOR) throw new Error('REGION.BIN is too long.');
    }
    return out;
  }

  /* ---------------- the Saturn program: combined with a sequence that comes from the user's program ---------------- */
  function unmask(iso, man, code) {
    const quarter = code.length >> 2; let x = (crc32(code.subarray(0, quarter)) ^ 0xffffffff) >>> 0, y = (crc32(code.subarray(quarter, 2 * quarter)) ^ 0xffffffff) >>> 0,
      z = (crc32(code.subarray(2 * quarter, 3 * quarter)) ^ 0xffffffff) >>> 0, w = (crc32(code.subarray(3 * quarter, 4 * quarter)) ^ 0xffffffff) >>> 0, n = 0, word = 0;
    for (const [at, size] of man.masked) for (let i = 0; i < size; i++) {
      if (!(n & 3)) { const t = (x ^ (x << 11)) >>> 0; x = y; y = z; z = w; w = (w ^ (w >>> 19) ^ t ^ (t >>> 8)) >>> 0; word = w; }
      iso[at + i] ^= (word >>> (8 * (n & 3))) & 255; n++;
    }
  }

  /* ---------------- MODE1/2352 sectors (Redump style): sync, header, EDC, ECC ---------------- */
  const EDC = new Uint32Array(256), ECC_F = new Uint8Array(256), ECC_B = new Uint8Array(256);
  for (let i = 0; i < 256; i++) {
    let e = i; for (let k = 0; k < 8; k++) e = e & 1 ? (e >>> 1) ^ 0xD8018001 : e >>> 1; EDC[i] = e >>> 0;
    const j = ((i << 1) ^ (i & 0x80 ? 0x11D : 0)) & 0xff; ECC_F[i] = j; ECC_B[i ^ j] = i;
  }
  function eccPart(s, o, major, minor, mmult, minc, off) {
    const size = major * minor;
    for (let mj = 0; mj < major; mj++) {
      let idx = (mj >> 1) * mmult + (mj & 1), a = 0, b = 0;
      for (let mn = 0; mn < minor; mn++) { const t = s[o + 12 + idx]; idx += minc; if (idx >= size) idx -= size; a ^= t; b ^= t; a = ECC_F[a]; }
      a = ECC_B[ECC_F[a] ^ b]; s[o + off + mj] = a; s[o + off + mj + major] = a ^ b;
    }
  }
  const bcd = (v) => (Math.floor(v / 10) << 4) | (v % 10);
  function mode1Sector(s, o, lba, data, d0) {
    s.fill(0, o, o + 2352); for (let i = 1; i < 11; i++) s[o + i] = 0xff;
    const a = lba + 150, m = Math.floor(a / 4500), r = a % 4500;
    s[o + 12] = bcd(m); s[o + 13] = bcd(Math.floor(r / 75)); s[o + 14] = bcd(r % 75); s[o + 15] = 1;
    s.set(data.subarray(d0, d0 + 2048), o + 16);
    let e = 0; for (let i = 0; i < 2064; i++) e = (e >>> 8) ^ EDC[(e ^ s[o + i]) & 0xff];
    s[o + 2064] = e & 255; s[o + 2065] = (e >>> 8) & 255; s[o + 2066] = (e >>> 16) & 255; s[o + 2067] = (e >>> 24) & 255;
    eccPart(s, o, 86, 24, 2, 86, 0x81C); eccPart(s, o, 52, 43, 86, 88, 0x8C8);
  }

  /* ---------------- one piece of work, here or on another thread ----------------
     shared: { man, G, shop, pool, board, proto (Int16Array), cuts (Map), filter, knee (Int16Array) } */
  function job(shared, kind, j) {
    const man = shared.man;
    if (kind === 'pack') {
      const packed = lzpack(packPlain(shared.G, shared.shop, j, shared.pool));
      if (packed.length !== j.packed) throw new Error('A graphics pack does not match its header. Please report this.');
      return packed.slice();
    }
    if (kind === 'sound') {       // j: { sonido, clips: [numbers] } -> [Int8Array]
      const r = man.sound.renders[j.sonido], mono = soundRender(shared.board, [[r.packet, 0]], r.seconds, man.sound.boot_seconds, 'mono');
      return j.clips.map((n) => { const op = man.sound.clips[n]; return soundClip(mono, op, shared.cuts.get(op.word), shared.proto); });
    }
    if (kind === 'track') {
      const pcm = soundRender(shared.board, j.orders, j.board_seconds, man.tracks.boot_seconds, 'stereo');
      return soundTrack(soundResample(shared.filter, pcm, 2), j, man.tracks, shared.knee);
    }
    throw new Error('unknown job');
  }
  function share(man, G, pool, board, aux) {     // aux(name) -> Uint8Array
    const i16 = (b) => new Int16Array(b.buffer.slice(b.byteOffset, b.byteOffset + b.length));
    const cuts = new Map(); man.sound.words.forEach((w, i) => cuts.set(w, man.sound.cut[i]));
    return { man, G, shop: shopCells(G, man.packs.shop), pool, board, proto: i16(aux('clip_filter')), cuts, filter: aux('track_filter').slice(), knee: i16(aux('knee')) };
  }

  /* ---------------- the whole job ---------------- */
  async function run(patch, zipFiles, inflateRaw, sink, log, progress, pool) {
    const step = async (f, t) => { const r = progress(f, t); if (r) await r; };
    const { man, body } = parseHead(patch), title = man.title;
    await step(0, 'Reading the ROM sets');
    const found = await readZips(zipFiles, man, inflateRaw, log);
    const need = (name, what) => { const g = group(man, found, name); if (g.missing.length) throw new Error(what + ': missing ' + g.missing.join(', ') + '.'); return g.files; };
    need('batcir', 'batcir.zip (the European set)'); need('program', 'batcir.zip');
    const gfxFiles = need('gfx', 'batcir.zip'), board = { program: null, samples: null, dsp: need('dsp', 'qsound_hle.zip')[0] };
    { const z = need('z80', 'batcir.zip'); board.program = new Uint8Array(0x40000); board.program.set(z[0], 0); board.program.set(z[1], z[0].length); }
    board.samples = swapped(need('samples', 'batcir.zip'));
    await step(0.005, 'Decrypting the program');
    const present = [program(man, found, 'batcir')]; let key = '';
    for (const [name, letter, label] of [['batcira', 'a', 'Asia'], ['batcirj', 'j', 'Japan']]) {
      const g = group(man, found, name);
      if (!g.missing.length) { present.push(program(man, found, name)); key += letter; log('REGION ' + label + ': found.'); }
      else if (g.files.length) log('The ' + label + ' set is not complete (missing ' + g.missing.join(', ') + '): left out.');
    }
    log('Regions on this disc: Europe' + (key.includes('a') ? ', Asia' : '') + (key.includes('j') ? ', Japan' : '') + '.');

    await step(0.01, 'Unpacking the patch');
    const all = await inflateRaw(body), iso = all.subarray(0, man.iso_size), aux = (n) => all.subarray(man.aux[n][0], man.aux[n][0] + man.aux[n][1]);
    unmask(iso, man, present[0].code);
    { // BC.ROM: each byte from the view the patch says
      const mask = aux('rom_mask'); let k = 0;
      for (const [where, size, address] of man.rom.segments) for (let i = 0; i < size; i++) { const m = mask[k++]; if (m === 1) iso[where + i] = present[0].data[address + i]; else if (m === 2) iso[where + i] = present[0].code[address + i]; }
    }
    iso.set(regionFile(man, present), man.region.at);
    await step(0.02, 'Graphics');
    const G = graphics(gfxFiles), shared = share(man, G, aux('packs_pool').slice(), board, aux);
    const runJobs = pool ? (await pool.init(shared), pool.map) : async (kind, jobs, each) => { for (let i = 0; i < jobs.length; i++) await each(i, job(shared, kind, jobs[i])); };

    { // the graphics packs
      const jobs = [], where = []; let done = 0;
      for (const f of man.packs.files) for (const p of f.packs) { jobs.push(p); where.push(f.at + p.sector * SECTOR + 128); }
      await runJobs('pack', jobs, async (i, packed) => { iso.set(packed, where[i]); done++; await step(0.02 + 0.13 * done / jobs.length, 'Graphics ' + done + ' / ' + jobs.length); });
      for (const f of man.packs.files) if (crcOf(iso.subarray(f.at, f.at + f.size)) !== f.crc32) throw new Error(f.name + ' does not match (CRC-32). Please report this.');
      log('Graphics OK (' + jobs.length + ' packs).');
    }
    { // the effects: every clip from the sound board, then the files
      const bySound = new Map(), clips = new Map(); let done = 0;
      man.sound.clips.forEach((op, n) => { if (!bySound.has(op.sonido)) bySound.set(op.sonido, []); bySound.get(op.sonido).push(n); });
      const jobs = Array.from(bySound, ([sonido, list]) => ({ sonido, clips: list }));
      await runJobs('sound', jobs, async (i, made) => { jobs[i].clips.forEach((n, k) => clips.set(n, made[k])); done++; await step(0.15 + 0.1 * done / jobs.length, 'Sound effects ' + done + ' / ' + jobs.length); });
      for (const f of man.sound.files) {
        for (const [at, n] of f.spots) { const d = clips.get(n); iso.set(new Uint8Array(d.buffer, d.byteOffset, d.length), f.at + at); }
        if (crcOf(iso.subarray(f.at, f.at + f.size)) !== f.crc32) throw new Error(f.name + ' does not match (CRC-32). Please report this.');
      }
      log('Sound effects OK (' + man.sound.files.length + ' files).');
    }

    const files = [], name = (t) => title + ' (' + t + ').bin';
    { // Track 01: MODE1/2352
      const exp = man.out['Track 01'][key], w = await sink.open(name('Track 01'), exp.size, exp.crc32), n = iso.length / 2048, CH = 1024;
      let crc = 0xffffffff;
      for (let l = 0; l < n; l += CH) {
        const m = Math.min(CH, n - l), buf = new Uint8Array(m * 2352);
        for (let i = 0; i < m; i++) mode1Sector(buf, i * 2352, l + i, iso, (l + i) * 2048);
        crc = crc32(buf, crc); await w.write(buf); await step(0.25 + 0.03 * l / n, 'Writing Track 01');
      }
      await w.close();
      if (hex8(crc) !== exp.crc32) throw new Error('Track 01 does not match (CRC-32). Please report this.');
      files.push('Track 01'); log('Track 01 OK.');
    }
    { // the music: each track from the sound board, with its pregap of silence at the front; written in order
      const list = man.tracks.list, ready = new Map(); let next = 0, done = 0;
      const flush = async () => {
        while (next < list.length && ready.has(next)) {
          const t = list[next], data = ready.get(next), tn = 'Track ' + String(t.track).padStart(2, '0'), exp = man.out[tn], gap = new Uint8Array(t.pregap * 2352);
          ready.delete(next); next++;
          if (data.length + gap.length !== exp.size || hex8(crc32(data, crc32(gap))) !== exp.crc32) throw new Error(tn + ' does not match (CRC-32). Please report this.');
          const w = await sink.open(name(tn), exp.size, exp.crc32); await w.write(gap); await w.write(data); await w.close();
          files.push(tn);
        }
      };
      await runJobs('track', list, async (i, data) => { ready.set(i, data); done++; await flush(); await step(0.28 + 0.72 * done / list.length, 'Music: ' + done + ' of ' + list.length + ' tracks'); });
      log('Music OK (' + list.length + ' tracks).');
    }
    let cue = '';
    for (const tn of files) {
      const n = tn.slice(6);
      cue += 'FILE "' + name(tn) + '" BINARY\r\n';
      cue += n === '01' ? '  TRACK 01 MODE1/2352\r\n    INDEX 01 00:00:00\r\n' : '  TRACK ' + n + ' AUDIO\r\n    INDEX 00 00:00:00\r\n    INDEX 01 00:02:00\r\n';
    }
    const cb = new TextEncoder().encode(cue), cw = await sink.open(title + '.cue', cb.length, crcOf(cb)); await cw.write(cb); await cw.close();
    await step(1, 'Done');
    return { folder: title, files: files.map(name).concat([title + '.cue']), regions: key };
  }
  return { crc32, hex8, crcOf, parseHead, readZips, program, decrypt, graphics, lzpack, packPlain, shopCells, regionFile, unmask, mode1Sector, job, share, run };
})();
if (typeof module !== 'undefined') module.exports = BcPatch;
