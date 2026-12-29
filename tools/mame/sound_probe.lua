-- Sondeo de órdenes de sonido (fase 4). Deja arrancar el juego, corta sus órdenes de sonido y manda al procesador de
-- sonido, una a una, las de una lista, apuntando cuándo. El sonido lo graba MAME (-wavwrite); con las marcas,
-- tools/sound_catalog.py parte el WAV.
--
-- El juego deja cada orden en la RAM compartida con el Z80 (los bytes impares de 0x618001 a 0x61801F) y pone a 00
-- el último para avisar; el Z80 lo devuelve a FF al recogerla. Para cortar las del juego, su aviso se cambia por FF
-- al escribirlo: el Z80 no ve nada y el juego cree que se ha entregado.
--
--   BC_SOUND_LIST    archivo: una orden por línea, 30 cifras hexadecimales (los bytes de 0x618001 a 0x61801D).
--                    Una línea puede llevar varias, separadas por espacios: las siguientes como IMÁGENES:ORDEN, y se
--                    mandan esas imágenes después de la primera (para ver cómo se cortan o qué hace una de sistema)
--   BC_SOUND_STOP    la orden de callar todo, en el mismo formato
--   BC_SOUND_OUT     archivo de marcas: "índice segundos cosa" (cosa: manda, calla, fin)
--   BC_SOUND_BOOT    imágenes de arranque antes de empezar (600)
--   BC_SOUND_WINDOW  imágenes que se deja sonar cada orden (480)
--   BC_SOUND_GAP     imágenes de silencio entre callar y la orden siguiente (60)
--   BC_SOUND_QS      (opcional) archivo donde apuntar lo que el Z80 escribe en el chip de sonido mientras suena cada
--                    orden: "índice microsegundos registro dato" (registro y dato del QSound, en hexadecimal;
--                    registro 100 + n: el Z80 cambia a su banco n). El microsegundo cuenta desde que se manda la orden.
local machine = manager.machine
local mem = machine.devices[":maincpu"].spaces["program"]
local function need(n) local v = os.getenv(n); assert(v and v ~= "", n .. " sin poner"); return v end
local function number(n, d) return math.tointeger(tonumber(os.getenv(n) or d)) end
local function bytes_of(text)
    local out = {}
    for pair in text:gmatch("%x%x") do out[#out + 1] = tonumber(pair, 16) end
    assert(#out == 15, "una orden son 15 bytes: " .. text)
    return out
end

local list = {}
for line in io.lines(need("BC_SOUND_LIST")) do
    local steps = {}
    for word in line:gmatch("%S+") do
        local at, order = word:match("^(%d+):(%x+)$")
        if #steps == 0 then at, order = 0, word end
        assert(order, "orden mal escrita: " .. word)
        steps[#steps + 1] = { at = math.tointeger(tonumber(at)), packet = bytes_of(order) }
    end
    if #steps > 0 then list[#list + 1] = steps end
end
local stop = bytes_of(need("BC_SOUND_STOP"))
local marks = assert(io.open(need("BC_SOUND_OUT"), "w"))
local boot, window, gap = number("BC_SOUND_BOOT", 600), number("BC_SOUND_WINDOW", 480), number("BC_SOUND_GAP", 60)

local quiet, own = false, false
bc_sound_tap = mem:install_write_tap(0x61801e, 0x61801f, "bc_sound", function(offset, data, mask)
    if quiet and not own and (mask & 0xff) ~= 0 then return data | 0xff end
end)

local function send(packet)
    if mem:read_u8(0x61801f) ~= 0xff then return false end      -- el Z80 aún no ha recogido la anterior
    own = true
    for k = 1, 15 do mem:write_u8(0x618001 + 2 * (k - 1), packet[k]) end
    mem:write_u8(0x61801f, 0x00)
    own = false
    return true
end
local function mark(index, what)
    marks:write(string.format("%d %.6f %s\n", index, machine.time:as_double(), what))
end

-- El Z80 escribe en el QSound por 0xd000 (dato alto), 0xd001 (dato bajo) y 0xd002 (registro: ahí se hace la escritura).
local chip = os.getenv("BC_SOUND_QS")
local chip_log, chip_index, chip_from, chip_high, chip_low = nil, 0, 0, 0, 0
if chip and chip ~= "" then
    chip_log = assert(io.open(chip, "w"))
    local z80 = machine.devices[":audiocpu"].spaces["program"]
    bc_sound_chip = z80:install_write_tap(0xd000, 0xd003, "bc_sound_chip", function(offset, data, mask)
        if offset == 0xd000 then chip_high = data
        elseif offset == 0xd001 then chip_low = data
        elseif chip_index > 0 then
            local us = math.floor((machine.time:as_double() - chip_from) * 1000000)
            if offset == 0xd002 then
                chip_log:write(string.format("%d %d %02x %04x\n", chip_index, us, data, chip_high << 8 | chip_low))
            else
                chip_log:write(string.format("%d %d %x 0\n", chip_index, us, 0x100 + (data & 0x0f)))
            end
        end
    end)
end

local frame, index, state, due = 0, 0, "arranque", boot
local step, began = 1, 0
bc_sound_frames = emu.add_machine_frame_notifier(function()
    frame = frame + 1
    if state == "suena" and step <= #list[index] and frame - began >= list[index][step].at then
        if send(list[index][step].packet) then
            mark(index, "sigue")
            step = step + 1
        end
    end
    if frame < due then return end
    if state == "arranque" or state == "suena" then
        if state == "arranque" then quiet = true end
        if not send(stop) then return end
        chip_index = 0
        mark(index, "calla")
        index = index + 1
        if index > #list then
            state, due = "fin", frame + gap
        else
            state, due = "silencio", frame + gap
        end
    elseif state == "silencio" then
        if not send(list[index][1].packet) then return end
        chip_index, chip_from = index, machine.time:as_double()
        mark(index, "manda")
        state, due, step, began = "suena", frame + window, 2, frame
    elseif state == "fin" then
        mark(index, "fin")
        marks:close()
        if chip_log then chip_log:close() end
        state, due = "nada", frame + 1000000
        machine:exit()
    end
end)
