# Envoltorio Windows (PowerShell 5.1 y 7.x). El trabajo real lo hace mirror.py.
#
#   powershell -ExecutionPolicy Bypass -File .\mirror\mirror.ps1 -WorkDir D:\coolstar-offline
#   .\mirror.ps1 -WorkDir D:\coolstar-offline -Rest @('--engine','python')
#
# Nota: NO necesitas wget. Si no está instalado, mirror.py usa su rastreador en
# Python puro automáticamente. En WSL, usa ./mirror.sh (idéntico a Linux).
param(
    [string]$WorkDir = "",
    [Parameter(ValueFromRemainingArguments = $true)] [string[]]$Rest
)
$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path

# --- 1. Refrescar el PATH del proceso desde el registro -----------------------
# winget acaba de instalar algo? Su carpeta ya está en el PATH del usuario, pero
# esta sesión de PowerShell se abrió antes y no la ve. La traemos sin reiniciar.
try {
    $machine = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $user    = [Environment]::GetEnvironmentVariable("Path", "User")
    $merged  = @($machine, $user, $env:Path) | Where-Object { $_ } | ForEach-Object {
        [Environment]::ExpandEnvironmentVariables($_)
    }
    $env:Path = ($merged -join [IO.Path]::PathSeparator)
} catch {
    Write-Verbose "No se pudo refrescar el PATH: $_"
}

# --- 2. Localizar Python real (no el alias de Microsoft Store) ----------------
function Test-Python([string]$exe) {
    try {
        $out = & $exe --version 2>&1
        return ($LASTEXITCODE -eq 0 -and "$out" -match "Python\s+3")
    } catch { return $false }
}

$py = $null
foreach ($cand in @("py", "python", "python3")) {
    $cmd = Get-Command $cand -ErrorAction SilentlyContinue
    if ($cmd -and (Test-Python $cmd.Source)) { $py = $cmd.Source; break }
}
if (-not $py) {
    Write-Host ""
    Write-Host "Falta Python 3. Instálalo con (el --source winget evita el error" -ForegroundColor Yellow
    Write-Host "0x8a15003b del origen msstore):" -ForegroundColor Yellow
    Write-Host ""
    Write-Host "  winget install --id Python.Python.3.12 -e --source winget --accept-package-agreements --accept-source-agreements" -ForegroundColor Cyan
    Write-Host ""
    Write-Host "Después CIERRA y reabre PowerShell (o vuelve a ejecutar este script,"
    Write-Host "que refresca el PATH por su cuenta) y repite el comando."
    Write-Host "Alternativa sin winget: descarga el instalador de https://www.python.org/downloads/"
    Write-Host "y marca 'Add python.exe to PATH'."
    Write-Host ""
    exit 2
}

# --- 3. Ejecutar el orquestador ----------------------------------------------
$argsList = @("$Here\mirror.py")
if ($WorkDir -ne "") { $argsList += @("--workdir", $WorkDir) }
if ($Rest) { $argsList += $Rest }

Write-Host "Python: $py"
& $py @argsList
exit $LASTEXITCODE
