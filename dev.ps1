[CmdletBinding()]
param(
    [Parameter(Mandatory, Position=0)]
    [ValidateSet('setup','deploy','start','restart','status','logs','stop')]
    [string]$Command,
    [ValidateSet('PC4','PC5','Both')]
    [string]$Target = 'Both',
    [switch]$Full
)
$ErrorActionPreference = 'Stop'
if ($Full -and $Command -ne 'deploy') { throw '-Full requires deploy' }
$python = Join-Path $PSScriptRoot 'build/qt-env/Scripts/python.exe'
if (!(Test-Path -LiteralPath $python)) { throw 'Prepare build/qt-env per docs/DEV_DEPLOYMENT.md' }
& $python -B "$PSScriptRoot/tools/dev/manage.py" $Command.ToLowerInvariant() $Target.ToUpperInvariant() ([int]$Full.IsPresent)
exit $LASTEXITCODE
