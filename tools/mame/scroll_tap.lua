-- Censo de casillas de los tres fondos (scroll 1, 2 y 3) por nivel o por zona. No cambia la ejecución: solo lee.
--
-- Cada BC_SCROLL_EVERY imágenes recorre los tres mapas de casillas (4096 entradas de 4 bytes cada uno; la primera
-- palabra es el código de casilla) y los apunta al nivel que marca el byte BC_SCROLL_STAGE en ese momento. Las
-- primeras BC_SCROLL_DEMO imágenes cuentan como "d" (demostración). Las bases de los mapas salen de los registros
-- CPS-A que escribe el juego (BC_SCROLL_CPSA: 804100 en CPS-2, 800100 en CPS-1 y CPS Dash):
--   base = 0x900000 + ((registro * 256) & 0x3c000)
-- Salida BC_SCROLL_OUT, líneas "nivel capa código veces" (código en hexadecimal); se reescribe cada 10 000 imágenes
-- y al terminar. Cuenta el mapa entero, no solo lo visible: incluye lo que el juego deja preparado fuera de pantalla.
local cpu = manager.machine.devices[":maincpu"]
local prog = cpu.spaces["program"]
local out = assert(os.getenv("BC_SCROLL_OUT"), "BC_SCROLL_OUT")
-- BC_SCROLL_STAGE puede llevar dos direcciones, "nivel,zona" (p. ej. ff5934,ff5d2e): entonces la etiqueta es
-- "nivel.zona" y el censo sale por zona del juego.
local stage_env = os.getenv("BC_SCROLL_STAGE") or "ff5934"
local stage_addr = tonumber(stage_env:match("^(%x+)"), 16)
local area_addr = stage_env:match(",(%x+)$")
if area_addr then area_addr = tonumber(area_addr, 16) end
local cpsa = tonumber(os.getenv("BC_SCROLL_CPSA") or "804100", 16)
local every = math.tointeger(tonumber(os.getenv("BC_SCROLL_EVERY") or "16"))
local demo = math.tointeger(tonumber(os.getenv("BC_SCROLL_DEMO") or "1000"))
local regs = {0, 0, 0}
local writes = 0
local seen = {}          -- seen[nivel][capa][código] = veces
local frame = 0

bc_scroll_cpsa = prog:install_write_tap(cpsa + 2, cpsa + 7, "bc_scroll_cpsa", function(offset, data, mem_mask)
    local k = (offset - cpsa - 2) >> 1
    if k >= 0 and k <= 2 and mem_mask == 0xffff then
        regs[k + 1] = data
        writes = writes + 1
    end
end)

local function scan()
    local label = frame < demo and "d" or tostring(prog:read_u8(stage_addr))
    if area_addr and frame >= demo then label = label .. "." .. tostring(prog:read_u8(area_addr)) end
    local s = seen[label]
    if not s then
        s = {{}, {}, {}}
        seen[label] = s
    end
    for k = 1, 3 do
        local base = 0x900000 + ((regs[k] * 256) & 0x3c000)
        local t = s[k]
        for e = 0, 4095 do
            local code = prog:read_u16(base + e * 4)
            t[code] = (t[code] or 0) + 1
        end
    end
end

local function dump()
    local f = assert(io.open(out, "w"))
    f:write(string.format("# imagenes %d escrituras_de_base %d registros %04x %04x %04x\n", frame, writes, regs[1], regs[2], regs[3]))
    for label, s in pairs(seen) do
        for k = 1, 3 do
            for code, n in pairs(s[k]) do
                f:write(string.format("%s %d %x %d\n", label, k, code, n))
            end
        end
    end
    f:close()
end

bc_scroll_frames = emu.add_machine_frame_notifier(function()
    frame = frame + 1
    if frame % every == 0 then scan() end
    if frame % 10000 == 0 then dump() end
end)
bc_scroll_stop = emu.add_machine_stop_notifier(dump)
