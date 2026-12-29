-- Cambia palabras del ROM de programa en la memoria de MAME (nunca en disco) y después carga otros scripts.
-- Sirve para ver qué hace el juego con otro byte de región sin tocar ningún archivo.
--   BC_POKE   "c0=0000,ca=1234"       dirección=palabra, en hexadecimal; lo que el 68000 lee como dato
--   BC_THEN   "ruta/a.lua;ruta/b.lua"  scripts que se cargan después, en ese orden
local region = manager.machine.memory.regions[":maincpu"]
local prog = manager.machine.devices[":maincpu"].spaces["program"]
for a, v in (os.getenv("BC_POKE") or ""):gmatch("(%x+)=(%x+)") do
    local addr, val = tonumber(a, 16), tonumber(v, 16)
    region:write_u16(addr, val)
    print(string.format("BC_POKE %06x leido %s", addr, prog:read_u16(addr) == val and "bien" or "MAL"))
end
for path in (os.getenv("BC_THEN") or ""):gmatch("[^;]+") do dofile(path) end
