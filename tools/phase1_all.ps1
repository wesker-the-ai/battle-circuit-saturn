# Rehace los informes de la fase 1 a partir de las grabaciones de work\mame. Lanzar desde la raíz del proyecto:
#
#   .\tools\phase1_all.ps1 -Map d-dinamico10 -Tag t4
#   .\tools\phase1_all.ps1 -Map d-dinamico10 -Tag t4 -Steps tables,fit
#
# -Map   mapa de código (work\static\MAPA) ya traducido y medido con tools\lift_measure.py
# -Tag   nombre de la tanda: los informes salen en work\census\TAG
# -Two   grabaciones con censo de uno o dos jugadores; -Four, las de cuatro; -Attract, la de demostración
# -Scroll  grabaciones con censo de fondos (scroll.txt); -Steps, qué pasos hacer
# No mide nada en MAME ni compila: solo lee lo que ya está grabado.
param(
    [string]$Map = 'd-dinamico10',
    [string]$Tag = 't4',
    [string[]]$Two = @('cen-1p-s1', 'cen-2p-s2', 'cen-4p-s3', 'cen2-1p-s11', 'cen2-2p-s12', 'cen2-4p-s13', 'cen2-2p-s14',
                       'cen3-4p-s23', 'cen3-2p-s24', 'cenjp-2p-s2', 'cenes-2p-s2'),
    [string[]]$Four = @('c4p-s3', 'c4p-s13', 'c4p-s23'),
    [string]$Attract = 'cen-attract',
    [string[]]$Scroll = @('scr-2p-s12', 'scr-4p-s13', 'scr-2p-s14', 'scr2-4p-s23', 'scr2-2p-s24', 'cenjp-2p-s2', 'cenes-2p-s2',
                          'c4p-s3', 'c4p-s13', 'c4p-s23'),
    [string[]]$Steps = @('exec', 'stages', 'native', 'areas', 'load', 'frames', 'tables', 'fit')
)
$ErrorActionPreference = 'Stop'
# Con "powershell -File" una lista llega como un solo texto con comas: se parte aquí.
$Two = @($Two | ForEach-Object { $_ -split ',' }); $Four = @($Four | ForEach-Object { $_ -split ',' })
$Scroll = @($Scroll | ForEach-Object { $_ -split ',' }); $Steps = @($Steps | ForEach-Object { $_ -split ',' })
$py = '.\.venv\Scripts\python.exe'
$out = "work\census\$Tag"
New-Item -ItemType Directory -Force $out | Out-Null
$cfg = "work\static\$Map\cfg.json"
$abi = "work\sh2\$Map-abi-Os\sizes.json"
$plain = "work\sh2\$Map-plain-Os\sizes.json"
$all = @($Two + $Four | Where-Object { Test-Path "work\mame\$_\exec\exec-final.txt" })
$two2 = @($Two | Where-Object { Test-Path "work\mame\$_\exec\exec-final.txt" })
$four2 = @($Four | Where-Object { Test-Path "work\mame\$_\exec\exec-final.txt" })
$scrollArgs = @($Scroll | Where-Object { Test-Path "work\mame\$_\scroll.txt" } | ForEach-Object { '--scroll'; "work\mame\$_\scroll.txt" })
"tanda $Tag, mapa $Map; con censo: $($all -join ' ')" | Tee-Object "$out\tanda.txt"

if ($Steps -contains 'exec') {
    & $py tools\exec_report.py --cfg $cfg --out "$out\exec" @($all + $Attract | ForEach-Object { "work\mame\$_\exec" }) | Set-Content -Encoding utf8 "$out\exec.txt"
    Get-Content "$out\exec.txt" | Select-Object -Last 1
}
if ($Steps -contains 'stages') {
    & $py tools\stage_report.py --config configs\batcir.yaml --cfg $cfg --sizes $abi --sizes $plain --attract "work\mame\$Attract" @scrollArgs --out "$out\niveles" @($all | ForEach-Object { "work\mame\$_" }) | Set-Content -Encoding utf8 "$out\niveles.txt"
    'niveles hecho'
}
if ($Steps -contains 'native') {
    & $py tools\native_plan.py --config configs\batcir.yaml --cfg $cfg --sizes $abi --attract "work\mame\$Attract" --out "$out\nativo-abi" @($all | ForEach-Object { "work\mame\$_" }) | Set-Content -Encoding utf8 "$out\nativo-abi.txt"
    & $py tools\native_plan.py --config configs\batcir.yaml --cfg $cfg --sizes $plain --attract "work\mame\$Attract" --out "$out\nativo-plain" @($all | ForEach-Object { "work\mame\$_" }) | Set-Content -Encoding utf8 "$out\nativo-plain.txt"
    'nativo hecho'
}
if ($Steps -contains 'areas') {
    & $py tools\area_report.py --config configs\batcir.yaml --json "$out\zonas-2p.json" @scrollArgs @($two2 | ForEach-Object { "work\mame\$_\golden.bin" }) | Set-Content -Encoding utf8 "$out\zonas-2p.txt"
    if ($four2) {
        & $py tools\area_report.py --config configs\batcir.yaml --json "$out\zonas-4p.json" @($four2 | ForEach-Object { "work\mame\$_\golden.bin" }) | Set-Content -Encoding utf8 "$out\zonas-4p.txt"
    }
    'zonas hecho'
}
if ($Steps -contains 'load') {
    $exact = @($two2 | Where-Object { $_ -notmatch '^cen-' })          # las tres primeras no llevan recuento exacto
    $solo = @($exact | Where-Object { $_ -match '-1p-' })              # las de un jugador van aparte
    $pair = @($exact | Where-Object { $_ -notmatch '-1p-' })
    & $py tools\load_report.py --config configs\batcir.yaml --json "$out\carga-2p.json" @($pair | ForEach-Object { "work\mame\$_" }) | Set-Content -Encoding utf8 "$out\carga-2p.txt"
    if ($solo) {
        & $py tools\load_report.py --config configs\batcir.yaml --json "$out\carga-1p.json" @($solo | ForEach-Object { "work\mame\$_" }) | Set-Content -Encoding utf8 "$out\carga-1p.txt"
    }
    if ($four2) {
        & $py tools\load_report.py --config configs\batcir.yaml --json "$out\carga-4p.json" @($four2 | ForEach-Object { "work\mame\$_" }) | Set-Content -Encoding utf8 "$out\carga-4p.txt"
    }
    'carga hecho'
}
if ($Steps -contains 'frames') {
    $g = @($two2 + $four2 | Where-Object { $_ -match 'cen3|c4p' } | ForEach-Object { "work\mame\$_\golden.bin" })
    & $py tools\frame_tiles.py --config configs\batcir.yaml --json "$out\sprites-por-imagen.json" @g | Set-Content -Encoding utf8 "$out\sprites-por-imagen.txt"
    & $py tools\tile_windows.py --config configs\batcir.yaml --json "$out\ventanas.json" @g | Set-Content -Encoding utf8 "$out\ventanas.txt"
    'sprites por imagen hecho'
}
if ($Steps -contains 'tables') {
    & $py tools\phase1_tables.py --stages "$out\niveles\stages.json" --native-abi "$out\nativo-abi\plan.json" --native-plain "$out\nativo-plain\plan.json" --zones "$out\ventanas.json" --areas "$out\zonas-2p.json" | Set-Content -Encoding utf8 "$out\tablas.md"
    "tablas en $out\tablas.md"
}
if ($Steps -contains 'fit') {
    $fitArgs = @('--stages', "$out\niveles\stages.json", '--areas', "$out\zonas-2p.json", '--json', "$out\encaje.json")
    if (Test-Path "$out\zonas-4p.json") { $fitArgs += @('--areas-4p', "$out\zonas-4p.json") }
    & $py tools\fit_report.py @fitArgs | Set-Content -Encoding utf8 "$out\encaje.md"
    "encaje en $out\encaje.md"
}
