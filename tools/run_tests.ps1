# Corre todos los tests de Clawdin (Python, mockup, motor de caras, firmware en la PC, Clawdin Studio, la CI, el relay, BLE y las piezas 3D).
#
#   powershell -ExecutionPolicy Bypass -File D:\clawdin\tools\run_tests.ps1
#   powershell -ExecutionPolicy Bypass -File D:\clawdin\tools\run_tests.ps1 -Only server,face
#   powershell -ExecutionPolicy Bypass -File D:\clawdin\tools\run_tests.ps1 -List
#
# Usa el python del venv del repo (.venv). La lógica está en tools\run_tests.py.
param(
    [string]$Only = "",
    [switch]$List,
    [switch]$VerboseOutput
)

$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Error "No encuentro $python. Creá el venv del repo primero (ver README.md)."
    exit 2
}

$runnerArgs = @((Join-Path $PSScriptRoot "run_tests.py"))
if ($Only) { $runnerArgs += @("--only", $Only) }
if ($List) { $runnerArgs += "--list" }
if ($VerboseOutput) { $runnerArgs += "--verbose" }

& $python @runnerArgs
exit $LASTEXITCODE
