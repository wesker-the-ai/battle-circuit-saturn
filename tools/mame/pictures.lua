-- Imágenes de MAME en fotogramas elegidos, para comparar con el modelo de vídeo del PC (fase 4).
-- Repite una grabación (misma ruta, misma EEPROM, mismas palabras cambiadas) sin volver a grabar la memoria: las
-- grabaciones de MAME son repetibles, así que la imagen del fotograma N es la de la grabación original.
--
--   BC_PIC_DIR           carpeta de salida: pics.bin, crcs.bin y, si se pide, el volcado de gráficos
--   BC_PIC_EVERY         "cada,racha[,desde]": cada tantos fotogramas se guardan `racha` seguidos (cada 0: ninguno)
--   BC_PIC_CRC           opcional, "1": anota además en crcs.bin la suma CRC-32 de la imagen de todos los fotogramas
--   BC_PIC_GFX           opcional: archivo donde volcar la región de gráficos de MAME (":gfx") antes de empezar
--   CPS2SAT_IRQ_TAP, CPS2SAT_IRQ_VECTOR, CPS2SAT_ROUTE, CPS2SAT_ROUTE_BITS, CPS2SAT_LAST: como en golden3.lua
--
-- pics.bin: por imagen "PIC2", u32 fotograma, u32 interrupciones tomadas hasta ese momento, u32 interrupciones
-- tomadas al acabar el fotograma anterior, u32 ancho, u32 alto y ancho x alto x 4 bytes tal como los da
-- screen:pixels() (0xAARRGGBB en el orden de bytes del PC: azul, verde, rojo, alfa).
-- crcs.bin: por fotograma u32 fotograma, u32 interrupciones, u32 interrupciones del anterior, u32 CRC-32 (la de
-- zlib) de esos mismos bytes.
-- Los enteros van en orden del 68000 (mayor primero).
-- Las imágenes son material del juego: se quedan en work/.

local function num(s) return math.tointeger(tonumber(s)) end
local function need(name) local v = os.getenv(name); assert(v and v ~= "", name .. " sin definir"); return v end
local function pair(s) local a, b = s:match("^%s*([^,]+),%s*([^,]+)%s*$"); return num(a), num(b) end

local machine = manager.machine
local cpu = machine.devices[":maincpu"]
local prog = cpu.spaces["program"]
local ops = cpu.spaces["opcodes"] or prog
local screen = assert(machine.screens[":screen"], "sin :screen")
local dir = need("BC_PIC_DIR")
local every, burst, first = need("BC_PIC_EVERY"):match("^(%d+),(%d+),?(%d*)$")
every, burst, first = num(every), num(burst), num(first ~= "" and first or "0")
local tap_lo, tap_hi = pair(need("CPS2SAT_IRQ_TAP"))
local vector = num(need("CPS2SAT_IRQ_VECTOR"))

local gfx_out = os.getenv("BC_PIC_GFX")
if gfx_out and gfx_out ~= "" then
    local region = assert(machine.memory.regions[":gfx"], "sin región :gfx")
    local f = assert(io.open(gfx_out, "wb"))
    local t, n = {}, 0
    for a = 0, region.size - 1 do
        n = n + 1
        t[n] = string.char(region:read_u8(a))
        if n == 65536 then f:write(table.concat(t)); t, n = {}, 0 end
    end
    f:write(table.concat(t))
    f:close()
    print(string.format("BC_PIC gfx %d bytes", region.size))
end

local irq = 0
bc_pic_tap = ops:install_read_tap(tap_lo, tap_hi, "bc_pic_irq", function()
    if cpu.state["PC"].value == vector then irq = irq + 1 end
end)

-- Ruta de entradas: igual que en golden3.lua.
local route = os.getenv("CPS2SAT_ROUTE")
local steps, last = {}, nil
local fields = {}
if route and route ~= "" then
    for spec in need("CPS2SAT_ROUTE_BITS"):gmatch("[^;]+") do
        local tag, name = spec:match("^(.-)|(.*)$")
        local port = assert(machine.ioport.ports[tag], "sin puerto " .. tag)
        fields[#fields + 1] = assert(port.fields[name], "sin campo " .. name .. " en " .. tag)
    end
    for l in io.lines(route) do
        local a, b = l:match("^(%d+) (%d+)")
        if a then steps[num(a)] = num(b) else last = num(l:match("^last (%d+)") or "") or last end
    end
end
last = num(os.getenv("CPS2SAT_LAST") or "") or last

local out = assert(io.open(dir .. "/pics.bin", "wb"))
local crcs, zlib = nil, nil
if os.getenv("BC_PIC_CRC") == "1" then
    zlib = require("zlib")
    crcs = assert(io.open(dir .. "/crcs.bin", "wb"))
end
local frame, saved, summed, before = 0, 0, 0, 0
bc_pic_frames = emu.add_machine_frame_notifier(function()
    frame = frame + 1
    local w = steps[frame]
    if w then
        for i, f in ipairs(fields) do
            if w & (1 << (i - 1)) ~= 0 then f:set_value(1) else f:clear_value() end
        end
    end
    local keep = every > 0 and frame >= first and (frame - first) % every < burst
    if keep or crcs then
        local px, pw, ph = screen:pixels()
        if crcs then
            crcs:write(string.pack(">I4I4I4I4", frame, irq, before, (zlib.crc32()(px))))
            summed = summed + 1
        end
        if keep then
            out:write(string.pack(">c4I4I4I4I4I4", "PIC2", frame, irq, before, pw, ph))
            out:write(px)
            saved = saved + 1
        end
    end
    before = irq
    if last and frame == last then
        out:close()
        if crcs then crcs:close() end
        print(string.format("BC_PIC %d imagenes, %d sumas", saved, summed))
        machine:exit()
    end
end)
