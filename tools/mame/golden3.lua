-- Captura de referencia para el comprobador del PC (fase 3). Derivada de cps2saturn/tools/mame/golden.lua (MIT),
-- con más memoria comparada y con las escrituras de entrada y salida además de las lecturas.
--
-- En cada entrada real a la interrupción de nivel 2 escribe: PC interrumpido, D0-D7, A0-A6, el A7 que tenía el
-- código interrumpido y la palabra de SR apilada; después la RAM de trabajo, los dos bancos físicos de la RAM de
-- objetos y la RAM de vídeo, solo lo que cambia desde la interrupción anterior.
-- Registra, en orden, cada lectura y cada escritura de los rangos de entrada y salida, y una marca por interrupción.
--
-- Ajustes por variables de entorno (las pone tools/golden3_run.py a partir de configs/batcir.yaml):
--   CPS2SAT_OUT          archivo de salida; CPS2SAT_OUT.io.txt recibe el registro de entrada y salida
--   CPS2SAT_IRQ_TAP      "primera,ultima" dirección de la primera instrucción del manejador
--   CPS2SAT_IRQ_VECTOR   valor de PC que marca una entrada real (no una lectura adelantada)
--   CPS2SAT_IO           "lo-hi;lo-hi" rangos de entrada y salida
--   CPS2SAT_MAXIRQ       interrupciones que se escriben (por omisión 30000)
--   CPS2SAT_ROUTE        ruta de entradas: líneas "fotograma palabra" y "last N"; CPS2SAT_ROUTE_BITS "puerto|campo;..."
--   CPS2SAT_LAST         fotograma en que termina (manda sobre el "last" de la ruta)
--   CPS2SAT_SAVE         "fotograma,fotograma" para guardar estados f<fotograma>
--
-- Archivo: "BCG3", u32 versión (1), u32 registros por interrupción (18), u32 regiones, y por región u32 base y
-- u32 bytes. Luego, por interrupción: "VBLK", u32 número, 18 x u32 (pc, d0-d7, a0-a6, a7, sr), u32 tramos y por
-- tramo u32 primera palabra, u32 palabras y los bytes. El índice de palabra cuenta las regiones seguidas.
-- Regiones: RAM de trabajo ff0000 (10000), RAM de objetos banco 1 (2000) y banco 2 (2000), RAM de vídeo 900000
-- (30000) y salida de objetos 400000 (c). Los dos bancos de objetos son los físicos de MAME (objram1 y objram2),
-- no la vista de 708000.
-- Todo en orden de bytes del 68000. La salida deriva del juego: se queda en work/.

local function num(s) return math.tointeger(tonumber(s)) end
local function pair(s) local a, b = s:match("^%s*([^,]+),%s*([^,]+)%s*$"); return num(a), num(b) end
local function need(name) local v = os.getenv(name); assert(v and v ~= "", name .. " sin definir"); return v end

local cpu = manager.machine.devices[":maincpu"]
local prog = cpu.spaces["program"]
local ops = cpu.spaces["opcodes"] or prog
local path = need("CPS2SAT_OUT")
local tap_lo, tap_hi = pair(need("CPS2SAT_IRQ_TAP"))
local vector = num(need("CPS2SAT_IRQ_VECTOR"))
local maxirq = num(os.getenv("CPS2SAT_MAXIRQ") or "30000")
local obj1 = assert(manager.machine.memory.shares[":objram1"], "sin objram1")
local obj2 = assert(manager.machine.memory.shares[":objram2"], "sin objram2")

local REGIONS = {{0xff0000, 0x10000}, {0x700000, 0x2000}, {0x708000, 0x2000}, {0x900000, 0x30000}, {0x400000, 0xc}}
local total = 0
for _, r in ipairs(REGIONS) do total = total + r[2] end

local out = assert(io.open(path, "wb"))
local iolog = assert(io.open(path .. ".io.txt", "w"))
out:write(string.pack(">c4I4I4I4", "BCG3", 1, 18, #REGIONS))
for _, r in ipairs(REGIONS) do out:write(string.pack(">I4I4", r[1], r[2])) end

local function share_bytes(sh)
    local t = {}
    for i = 0, 0x1ffc, 4 do t[#t + 1] = string.pack(">I4", sh:read_u32(i)) end
    return table.concat(t)
end

local function image()
    return table.concat({prog:read_range(0xff0000, 0xffffff, 8), share_bytes(obj1), share_bytes(obj2),
                         prog:read_range(0x900000, 0x92ffff, 8), prog:read_range(0x400000, 0x40000b, 8)})
end

local prev = string.rep("\0", total)
local function delta(cur)
    local runs, n = {}, 0
    local sub = string.sub
    for big = 0, total - 1, 4096 do
        local e = math.min(big + 4096, total)
        if sub(cur, big + 1, e) ~= sub(prev, big + 1, e) then
            for mid = big, e - 1, 64 do
                local e2 = math.min(mid + 64, e)
                if sub(cur, mid + 1, e2) ~= sub(prev, mid + 1, e2) then
                    local i = mid
                    while i < e2 do
                        if sub(cur, i + 1, i + 4) ~= sub(prev, i + 1, i + 4) then
                            local s = i
                            i = i + 4
                            while i < e2 and sub(cur, i + 1, i + 4) ~= sub(prev, i + 1, i + 4) do i = i + 4 end
                            n = n + 1
                            runs[n] = string.pack(">I4I4", s // 4, (i - s) // 4) .. sub(cur, s + 1, i)
                        else
                            i = i + 4
                        end
                    end
                end
            end
        end
    end
    out:write(string.pack(">I4", n)); out:write(table.concat(runs))
    prev = cur
end

local irq = 0
bc_g3_tap_irq = ops:install_read_tap(tap_lo, tap_hi, "bc_g3_irq", function()
    -- El aviso salta también con la lectura adelantada; en una entrada real PC vale aún el vector y el marco está en SP.
    if cpu.state["PC"].value ~= vector then return end
    if irq < maxirq then
        local sp = cpu.state["SP"].value
        local sr = prog:read_u16(sp)
        local rr = {prog:read_u32(sp + 2) & 0xffffff}
        for i = 0, 7 do rr[#rr + 1] = cpu.state["D" .. i].value end
        for i = 0, 6 do rr[#rr + 1] = cpu.state["A" .. i].value end
        rr[#rr + 1] = (sr & 0x2000) ~= 0 and (sp + 6) & 0xffffffff or cpu.state["USP"].value
        rr[#rr + 1] = sr
        out:write(string.pack(">c4I4", "VBLK", irq))
        out:write(string.pack(">" .. string.rep("I4", 18), table.unpack(rr)))
        delta(image())
    end
    irq = irq + 1
    iolog:write("V\n")
end)

function bc_g3_irq() return irq end

bc_g3_io_taps = {}
for lo, hi in (os.getenv("CPS2SAT_IO") or ""):gmatch("(%w+)%-(%w+)") do
    local k = #bc_g3_io_taps
    bc_g3_io_taps[k + 1] = prog:install_read_tap(num(lo), num(hi), "bc_g3_r" .. k,
        function(off, data, mask) iolog:write(string.format("%x %x %x\n", off, data, mask)) end)
    bc_g3_io_taps[k + 2] = prog:install_write_tap(num(lo), num(hi), "bc_g3_w" .. k,
        function(off, data, mask) iolog:write(string.format("w %x %x %x\n", off, data, mask)) end)
end
bc_g3_flush = emu.add_machine_frame_notifier(function() iolog:flush(); out:flush() end)

-- Ruta de entradas y estados guardados: igual que en la captura del kit.
local route = os.getenv("CPS2SAT_ROUTE")
local saves = {}
for n in (os.getenv("CPS2SAT_SAVE") or ""):gmatch("%d+") do saves[num(n)] = true end
local steps, last = {}, nil
local fields = {}
if route and route ~= "" then
    for spec in need("CPS2SAT_ROUTE_BITS"):gmatch("[^;]+") do
        local tag, name = spec:match("^(.-)|(.*)$")
        local port = assert(manager.machine.ioport.ports[tag], "sin puerto " .. tag)
        fields[#fields + 1] = assert(port.fields[name], "sin campo " .. name .. " en " .. tag)
    end
    for l in io.lines(route) do
        local a, b = l:match("^(%d+) (%d+)")
        if a then steps[num(a)] = num(b) else last = num(l:match("^last (%d+)") or "") or last end
    end
end
last = num(os.getenv("CPS2SAT_LAST") or "") or last
local frame = 0
bc_g3_frames = emu.add_machine_frame_notifier(function()
    frame = frame + 1
    local w = steps[frame]
    if w then
        for i, f in ipairs(fields) do
            if w & (1 << (i - 1)) ~= 0 then f:set_value(1) else f:clear_value() end
        end
    end
    if saves[frame] then manager.machine:save("f" .. frame) end
    if last and frame == last then
        iolog:close(); out:close()
        manager.machine:exit()
    end
end)
