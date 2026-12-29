-- Busca rutinas que leen como dato lo que el programa guarda cifrado (sumas de comprobación, protecciones), y
-- quién escribe en un rango de RAM. Solo anota direcciones y recuentos.
--   BC_CODEMASK      archivo con un byte por palabra del programa: 1 = código (tools/code_spaces_report.py)
--   BC_SELFREAD_OUT  archivo de salida, texto
--   BC_LAST          imagen en la que termina
--   BC_WATCH         "lo-hi" (hex) opcional: anota qué PC escribe en ese rango de RAM
local cpu = manager.machine.devices[":maincpu"]
local prog = cpu.spaces["program"]
local f = assert(io.open(assert(os.getenv("BC_CODEMASK"), "BC_CODEMASK"), "rb"))
local mask = f:read("a"); f:close()
local last = math.tointeger(tonumber(os.getenv("BC_LAST") or "3000"))
local reads, writes, frame = {}, {}, 0

bc_selfread = prog:install_read_tap(0, #mask * 2 - 1, "bc_selfread", function(offset, data, mem_mask)
    if mask:byte((offset >> 1) + 1) == 1 then
        local pc = cpu.state["PC"].value
        local r = reads[pc]
        if not r then r = {n = 0, lo = offset, hi = offset, first = frame}; reads[pc] = r end
        r.n = r.n + 1
        if offset < r.lo then r.lo = offset end
        if offset > r.hi then r.hi = offset end
        r.last = frame
    end
end)

local watch = os.getenv("BC_WATCH")
if watch and watch ~= "" then
    local lo, hi = watch:match("(%x+)%-(%x+)")
    bc_watch = prog:install_write_tap(tonumber(lo, 16), tonumber(hi, 16), "bc_watch", function(offset, data, mem_mask)
        local pc = cpu.state["PC"].value
        local w = writes[pc]
        if not w then w = {n = 0, lo = offset, hi = offset, first = frame}; writes[pc] = w end
        w.n = w.n + 1
        if offset < w.lo then w.lo = offset end
        if offset > w.hi then w.hi = offset end
        w.last = frame
    end)
end

local function dump()
    local out = assert(io.open(assert(os.getenv("BC_SELFREAD_OUT"), "BC_SELFREAD_OUT"), "w"))
    for name, t in pairs({R = reads, W = writes}) do
        local keys = {}
        for pc in pairs(t) do keys[#keys + 1] = pc end
        table.sort(keys)
        for _, pc in ipairs(keys) do
            local r = t[pc]
            out:write(string.format("%s pc %06x n %d de %06x a %06x imagenes %d-%d\n", name, pc, r.n, r.lo, r.hi, r.first, r.last))
        end
    end
    out:close()
end

bc_selfread_frames = emu.add_machine_frame_notifier(function()
    frame = frame + 1
    if frame == last then dump(); manager.machine:exit() end
end)
