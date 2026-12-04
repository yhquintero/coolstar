# Envoltorio Windows (PowerShell). Todo el trabajo real lo hace mirror.py.
#   powershell -ExecutionPolicy Bypass -File .\mirror.ps1
#   .\mirror.ps1 -WorkDir D:\coolstar-offline
# Si prefieres WSL, usa ./mirror.sh: el procedimiento es idéntico al de Linux.
param(
    [string]$WorkDir = "",
    [Parameter(ValueFromRemainingArguments = $true)] [string[]]$Rest
)
$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path

$py = $null
foreach ($cand in @("py", "python", "python3")) {
    $cmd = Get-Command $cand -ErrorAction SilentlyContinue
    if ($cmd) { $py = $cmd.Source; break }
}
if (-not $py) {
    Write-Error "Falta Python 3. Instálalo con:  winget install --id Python.Python.3.12 -e"
    exit 2
}

$argsList = @("$Here\mirror.py")
if ($WorkDir -ne "") { $argsList += @("--workdir", $WorkDir) }
if ($Rest) { $argsList += $Rest }

& $py @argsList
exit $LASTEXITCODE
