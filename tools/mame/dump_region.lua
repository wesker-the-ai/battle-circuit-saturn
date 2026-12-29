-- Vuelca una región de memoria de MAME a un archivo y sale (fase 4: las muestras del QSound).
--   BC_REGION      etiqueta de la región (":qsound")
--   BC_REGION_OUT  archivo de salida
local function need(n) local v = os.getenv(n); assert(v and v ~= "", n .. " sin poner"); return v end
local region = manager.machine.memory.regions[need("BC_REGION")]
assert(region, "no hay región " .. need("BC_REGION"))
local out = assert(io.open(need("BC_REGION_OUT"), "wb"))
local size, chunk = region.size, {}
for at = 0, size - 1 do
    chunk[#chunk + 1] = string.char(region:read_u8(at))
    if #chunk == 65536 then out:write(table.concat(chunk)); chunk = {} end
end
out:write(table.concat(chunk))
out:close()
manager.machine:exit()
