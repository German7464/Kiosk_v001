param(
    [Parameter(Mandatory = $true)][string]$Scenario,
    [switch]$Mobile,
    [switch]$Visible,
    [string]$CaseArgument
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$venv = Join-Path $root '.venv/Scripts/python.exe'
$python = if ($env:KIOSK_BROWSER_PYTHON) { $env:KIOSK_BROWSER_PYTHON }
    elseif (Test-Path -LiteralPath $venv) { $venv }
    else { (Get-Command python -ErrorAction Stop).Source }
$arguments = @('-m', 'tools.browser_checks', '--scenario', $Scenario)
if ($Mobile) { $arguments += '--mobile' }
if ($Visible) { $arguments += '--visible' }
if ($CaseArgument) { $arguments += @('--case-arg', $CaseArgument) }
Push-Location $root
try {
    & $python @arguments
    $code = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $code
