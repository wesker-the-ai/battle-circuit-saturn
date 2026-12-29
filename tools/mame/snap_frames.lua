-- Guarda una imagen de MAME en las imágenes pedidas y sale. Para mirar qué hay en pantalla en un punto de una captura.
-- Las imágenes son material del juego: fuera de git.
--   BC_SNAP_FRAMES  "600,1800,3000"   números de imagen, contados como en golden.lua del kit
--   BC_SNAP_LAST    imagen en la que termina (por defecto, la última pedida)
-- MAME las deja en -snapshot_directory, numeradas en el orden en que se piden.
local want, last = {}, 0
for n in (os.getenv("BC_SNAP_FRAMES") or ""):gmatch("%d+") do
    local v = math.tointeger(tonumber(n))
    want[v] = true
    if v > last then last = v end
end
last = math.tointeger(tonumber(os.getenv("BC_SNAP_LAST") or "") or last) or last
local frame = 0
bc_snap = emu.add_machine_frame_notifier(function()
    frame = frame + 1
    if want[frame] then manager.machine.video:snapshot() end
    if frame >= last then manager.machine:exit() end
end)
