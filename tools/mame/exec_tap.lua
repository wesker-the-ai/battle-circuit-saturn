-- Censo de ejecución: qué instrucciones del 68000 se ejecutan, cuántas lecturas de código hace cada una, a dónde
-- van los saltos calculados y cuánto trabaja el procesador en cada imagen. Solo anota direcciones y recuentos.
--   BC_EXEC_OUT     carpeta de salida (debe existir)
--   BC_EXEC_LAST    imagen en la que termina (0 = lo decide otro guion)
--   BC_EXEC_MARKS   "f1,f2,..." imágenes en las que vuelca el recuento acumulado; siempre vuelca al terminar
--   BC_EXEC_SITES   archivo de texto con direcciones hex de saltos calculados (opcional)
--   BC_EXEC_IDLE    "lo-hi" (hex): instrucciones del bucle de espera, para contarlas aparte en cada imagen (opcional)
--   BC_EXEC_END     fin del rango vigilado (hex); por defecto 380000
--   BC_EXEC_DATA    1 = cuenta además las lecturas de datos del ROM por bloques de 256 bytes (data-NNNNNN.txt)
--   BC_EXEC_DETAIL  "lo-hi": imágenes de las que guarda el recuento por separado (detail-NNNNNN.txt)
-- Salidas: exec-NNNNNN.txt ("pc lecturas", acumulado hasta esa imagen), targets.txt ("origen destino veces"),
-- frames.txt ("imagen lecturas lecturas_de_espera instrucciones_nuevas instrucciones instrucciones_de_espera";
-- las dos últimas cuentan cambios de instrucción, sin depender de cuántas palabras lee cada una).
-- Cada instrucción lee tantas palabras de código como ocupa (un salto tomado lee dos), así que
-- ejecuciones = lecturas / palabras. CURPC es la dirección de la instrucción en curso.
local cpu = manager.machine.devices[":maincpu"]
local ops = cpu.spaces["opcodes"] or cpu.spaces["program"]   -- CPS-1 y CPS Dash no tienen vista de código aparte
local curpc = cpu.state["CURPC"]
local out = assert(os.getenv("BC_EXEC_OUT"), "BC_EXEC_OUT")
local last = math.tointeger(tonumber(os.getenv("BC_EXEC_LAST") or "0"))
local rom_end = tonumber(os.getenv("BC_EXEC_END") or "380000", 16)

local marks = {}
for f in (os.getenv("BC_EXEC_MARKS") or ""):gmatch("%d+") do marks[math.tointeger(tonumber(f))] = true end

local sites = {}
local sites_file = os.getenv("BC_EXEC_SITES")
if sites_file and sites_file ~= "" then
    for line in io.lines(sites_file) do
        for a in line:gmatch("%x+") do sites[tonumber(a, 16)] = {} end
    end
end

local idle_lo, idle_hi = -1, -1
local idle_txt = os.getenv("BC_EXEC_IDLE")
if idle_txt and idle_txt ~= "" then
    local lo, hi = idle_txt:match("(%x+)%-(%x+)")
    idle_lo, idle_hi = tonumber(lo, 16), tonumber(hi, 16)
end

local counts, prev, frame = {}, -1, 0
local total, idle, fresh, icount, iidle = 0, 0, 0, 0, 0
local frames = assert(io.open(out .. "/frames.txt", "w"))

-- BC_EXEC_DETAIL "lo-hi": en esas imágenes guarda además el recuento de cada imagen por separado (detail-NNNNNN.txt)
local det_lo, det_hi, cur = -1, -1, nil
local det_txt = os.getenv("BC_EXEC_DETAIL")
if det_txt and det_txt ~= "" then
    local lo, hi = det_txt:match("(%d+)%-(%d+)")
    det_lo, det_hi = math.tointeger(tonumber(lo)), math.tointeger(tonumber(hi))
end

bc_exec_tap = ops:install_read_tap(0, rom_end - 1, "bc_exec", function(offset, data, mem_mask)
    local pc = curpc.value
    local n = counts[pc]
    if n then counts[pc] = n + 1 else counts[pc] = 1; fresh = fresh + 1 end
    total = total + 1
    if pc >= idle_lo and pc <= idle_hi then idle = idle + 1 end
    if cur then cur[pc] = (cur[pc] or 0) + 1 end
    if pc ~= prev then
        icount = icount + 1
        if pc >= idle_lo and pc <= idle_hi then iidle = iidle + 1 end
        local s = sites[prev]
        if s then s[pc] = (s[pc] or 0) + 1 end
        prev = pc
    end
end)

-- BC_EXEC_DATA=1: lecturas de datos del ROM por bloques de 256 bytes (data-NNNNNN.txt, acumulado: "bloque lecturas")
local dblocks = nil
if os.getenv("BC_EXEC_DATA") == "1" then
    dblocks = {}
    bc_exec_data = cpu.spaces["program"]:install_read_tap(0, rom_end - 1, "bc_exec_data", function(offset, data, mem_mask)
        local b = offset >> 8
        dblocks[b] = (dblocks[b] or 0) + 1
    end)
end

-- BC_EXEC_SCROLL=1: códigos de casilla que el juego deja en los tres mapas de fondo (scroll-NNNNNN.txt, acumulado:
-- "capa código veces"). Mira los mapas cada 16 imágenes; las bases salen de los registros CPS-A que escribe el juego.
local scroll, scroll_regs = nil, {0, 0, 0}
if os.getenv("BC_EXEC_SCROLL") == "1" then
    scroll = {{}, {}, {}}
    -- registros CPS-A: 0x804100 en CPS-2 (0x800100 en CPS-1 y CPS Dash; BC_EXEC_CPSA lo cambia)
    local cpsa = tonumber(os.getenv("BC_EXEC_CPSA") or "804100", 16)
    bc_exec_cpsa = cpu.spaces["program"]:install_write_tap(cpsa + 2, cpsa + 7, "bc_exec_cpsa", function(offset, data, mem_mask)
        local k = (offset - cpsa - 2) >> 1
        if k >= 0 and k <= 2 and mem_mask == 0xffff then scroll_regs[k + 1] = data end
    end)
end
local function scan_scroll()
    local prog = cpu.spaces["program"]
    for k = 1, 3 do
        local base = 0x900000 + ((scroll_regs[k] * 256) & 0x3c000)
        local t = scroll[k]
        for e = 0, 4095 do
            local code = prog:read_u16(base + e * 4)
            t[code] = (t[code] or 0) + 1
        end
    end
end

local function dump_table(path, t)
    local keys = {}
    for k in pairs(t) do keys[#keys + 1] = k end
    table.sort(keys)
    local f = assert(io.open(path, "w"))
    for _, k in ipairs(keys) do f:write(string.format("%x %d\n", k, t[k])) end
    f:close()
end

local function dump(name)
    dump_table(string.format("%s/exec-%s.txt", out, name), counts)
    if dblocks then dump_table(string.format("%s/data-%s.txt", out, name), dblocks) end
    if scroll then
        local f = assert(io.open(string.format("%s/scroll-%s.txt", out, name), "w"))
        for k = 1, 3 do
            for code, n in pairs(scroll[k]) do f:write(string.format("%d %x %d\n", k, code, n)) end
        end
        f:close()
    end
    local f = assert(io.open(out .. "/targets.txt", "w"))
    local keys = {}
    for s in pairs(sites) do keys[#keys + 1] = s end
    table.sort(keys)
    for _, s in ipairs(keys) do
        local ts = {}
        for t in pairs(sites[s]) do ts[#ts + 1] = t end
        table.sort(ts)
        for _, t in ipairs(ts) do f:write(string.format("%x %x %d\n", s, t, sites[s][t])) end
    end
    f:close()
end

bc_exec_frames = emu.add_machine_frame_notifier(function()
    frame = frame + 1
    frames:write(string.format("%d %d %d %d %d %d\n", frame, total, idle, fresh, icount, iidle))
    total, idle, fresh, icount, iidle = 0, 0, 0, 0, 0
    if scroll and frame % 16 == 0 then scan_scroll() end
    if cur then dump_table(string.format("%s/detail-%06d.txt", out, frame), cur) end
    cur = (frame + 1 >= det_lo and frame + 1 <= det_hi) and {} or nil
    if marks[frame] then dump(string.format("%06d", frame)) end
    if last > 0 and frame == last then
        dump("final"); frames:close(); manager.machine:exit()
    end
end)

bc_exec_stop = emu.add_machine_stop_notifier(function()
    if not (last > 0 and frame >= last) then dump("final"); frames:close() end
end)
