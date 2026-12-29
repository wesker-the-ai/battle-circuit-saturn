-- Referencia de la batería de semántica (tools/sem_audit.py): ejecuta en el 68000 de MAME tramos de instrucciones
-- reales del juego, un caso por imagen, con los registros, las banderas y la RAM que diga cada caso.
--   BC_SEM_CASES  archivo de casos: "ID UNIDAD INICIO NSALIDAS S.. D0..D7 A0..A7 CCR NPOKES [DIR VALOR].." (hex)
--   BC_SEM_RAM    imagen inicial de la RAM de trabajo (65536 bytes)
--   BC_SEM_OUT    salida: "ID SALIDA PC D0..D7 A0..A7 CCR MARCA | despl:byte ..."
--   BC_SEM_SPIN   dirección (hex) de la zona de espera en la vista de código; por defecto 37ff00
-- SALIDA es el índice de la salida alcanzada o x<pc> si el procesador acabó en otro sitio (excepción). MARCA es w
-- si el caso tocó memoria que no es RAM de trabajo ni ROM (caso no válido) y - si no. Cada salida se parchea en la
-- memoria de MAME con una palabra (bra.s *, el procesador se queda ahí) y se restaura después: no se escribe en
-- ningún archivo. Los saltos por registro apuntan a los huecos de espera, que ya tienen esa palabra.
local cpu = manager.machine.devices[":maincpu"]
local prog = cpu.spaces["program"]
local st = cpu.state
local share = manager.machine.memory.shares[":decrypted_opcodes"]
local out = assert(io.open(assert(os.getenv("BC_SEM_OUT"), "BC_SEM_OUT"), "w"))
local SPIN = tonumber(os.getenv("BC_SEM_SPIN") or "37ff00", 16)
local REG = {"D0", "D1", "D2", "D3", "D4", "D5", "D6", "D7", "A0", "A1", "A2", "A3", "A4", "A5", "A6", "SP"}
local f = assert(io.open(assert(os.getenv("BC_SEM_RAM"), "BC_SEM_RAM"), "rb"))
local img = f:read("a")
f:close()
local lines = io.lines((assert(os.getenv("BC_SEM_CASES"), "BC_SEM_CASES")))   -- assert devuelve todos sus argumentos

-- Memoria auxiliar: no es RAM de trabajo, pero en MAME es memoria normal (salida de objetos, memoria añadida y RAM
-- de vídeo). Se prueba como la RAM: el caso pone lo que se lee y se anotan las palabras que se escriben.
local AUX = {{0x400000, 0x40000b}, {0x660000, 0x663fff}, {0x900000, 0x92ffff}}
local quiet, wild, touched, touched_aux = true, false, {}, {}
local cur = nil                                   -- el caso en curso
bc_sem_taps = {}                                  -- global: los manejadores no se pueden perder
bc_sem_taps[1] = prog:install_write_tap(0xff0000, 0xffffff, "bc_sem_w", function(offset, data, mask)
    if not quiet then touched[#touched + 1] = offset & 0xfffe end
end)
-- Una palabra de memoria auxiliar que el caso no ha puesto tiene un contenido que solo conoce MAME: si el caso la
-- lee o la escribe, no vale (pasa en los tramos, que cargan direcciones en registros).
for n, r in ipairs(AUX) do
    bc_sem_taps[#bc_sem_taps + 1] = prog:install_write_tap(r[1], r[2], "bc_sem_a" .. n, function(offset, data, mask)
        if quiet then return end
        local w = offset & 0xfffffe
        if cur.aux[w] == nil then wild = true else touched_aux[#touched_aux + 1] = w end
    end)
    bc_sem_taps[#bc_sem_taps + 1] = prog:install_read_tap(r[1], r[2], "bc_sem_b" .. n, function(offset, data, mask)
        if not quiet and cur.aux[offset & 0xfffffe] == nil then wild = true end
    end)
end
local function mark() if not quiet then wild = true end end
-- Todo lo demás que no sea RAM de trabajo ni ROM: el caso no vale (escribir en el ROM tampoco).
for n, r in ipairs({{0x380000, 0x3fffff}, {0x40000c, 0x65ffff}, {0x664000, 0x8fffff}, {0x930000, 0xfeffff}}) do
    bc_sem_taps[#bc_sem_taps + 1] = prog:install_read_tap(r[1], r[2], "bc_sem_r" .. n, mark)
    bc_sem_taps[#bc_sem_taps + 1] = prog:install_write_tap(r[1], r[2], "bc_sem_x" .. n, mark)
end
bc_sem_taps[#bc_sem_taps + 1] = prog:install_write_tap(0x000000, 0x37ffff, "bc_sem_x0", mark)

local function img8(off) return img:byte(off + 1) end
local function restore(off)                       -- palabra de la RAM, a su valor inicial
    prog:write_u16(0xff0000 + off, img8(off) * 256 + img8(off + 1))
end

local frame, done = 0, false

local function finish()
    quiet = true
    local pc, exit = st["CURPC"].value, nil
    for k = 0, cur.n - 1 do if pc == cur.exits[k] then exit = k end end
    local parts = {cur.id, exit and tostring(exit) or string.format("x%x", pc), string.format("%x", pc)}
    for k = 1, 16 do parts[#parts + 1] = string.format("%x", st[REG[k]].value) end
    parts[#parts + 1] = string.format("%x", st["SR"].value & 0x1f)
    parts[#parts + 1] = wild and "w" or "-"
    parts[#parts + 1] = "|"
    local words, seen = {}, {}
    for _, off in ipairs(touched) do if not seen[off] then seen[off] = true; words[#words + 1] = off end end
    table.sort(words)
    for _, off in ipairs(words) do
        for b = off, off + 1 do
            local now, base = prog:read_u8(0xff0000 + b), cur.pokes[b] or img8(b)
            if now ~= base then parts[#parts + 1] = string.format("%x:%x", b, now) end
        end
        restore(off)
    end
    for b, _ in pairs(cur.pokes) do restore(b & 0xfffe) end
    words, seen = {}, {}
    for _, ad in ipairs(touched_aux) do if not seen[ad] then seen[ad] = true; words[#words + 1] = ad end end
    table.sort(words)
    for _, ad in ipairs(words) do                  -- memoria auxiliar: dirección entera
        for b = ad, ad + 1 do
            local now, base = prog:read_u8(b), cur.aux[b]
            if now ~= base then parts[#parts + 1] = string.format("%x:%x", b, now) end
        end
    end
    for k = #cur.patch, 1, -1 do share:write_u16(cur.patch[k][1], cur.patch[k][2]) end
    out:write(table.concat(parts, " "), "\n")
end

local function start(line)
    local t, p = {}, 4
    for tok in line:gmatch("%S+") do t[#t + 1] = tok end
    cur = {id = t[1], patch = {}, pokes = {}, aux = {}, exits = {}}
    quiet = true
    local a, nx = tonumber(t[3], 16), tonumber(t[4], 16)
    cur.n = nx
    for k = 0, nx - 1 do
        p = p + 1
        local e = tonumber(t[p], 16)
        cur.exits[k] = e
        if e < SPIN or e >= SPIN + 64 then            -- salida en el código: una palabra, bra.s * (el procesador espera ahí)
            cur.patch[#cur.patch + 1] = {e, share:read_u16(e)}
            share:write_u16(e, 0x60fe)
        end
    end
    for k = 1, 16 do p = p + 1; st[REG[k]].value = tonumber(t[p], 16) end
    p = p + 1
    local ccr = tonumber(t[p], 16)
    p = p + 1
    for _ = 1, tonumber(t[p], 16) do
        local ad, v = tonumber(t[p + 1], 16), tonumber(t[p + 2], 16)
        p = p + 2
        prog:write_u8(ad, v)
        if ad >= 0xff0000 then cur.pokes[ad - 0xff0000] = v else cur.aux[ad] = v end
    end
    st["SR"].value = 0x2700 | ccr
    st["PC"].value = a
    wild, touched, touched_aux = false, {}, {}
    quiet = false
end

local function step()
    if frame == 3 then
        for off = 0, 0xfffe, 2 do restore(off) end
        for k = 0, 7 do share:write_u16(SPIN + 8 * k, 0x60fe) end      -- bra.s * en cada hueco de espera
    end
    if cur then finish() end
    local line = lines()
    if not line or line == "" then
        out:close(); done = true; manager.machine:exit()
        return
    end
    start(line)
end

bc_sem_frames = emu.add_machine_frame_notifier(function()
    frame = frame + 1
    if frame < 3 or done then return end
    local ok, err = pcall(step)
    if not ok then                                 -- un fallo del guion no deja a MAME dando vueltas
        print("BC_SEM ERROR " .. tostring(err))
        done = true
        manager.machine:exit()
    end
end)
