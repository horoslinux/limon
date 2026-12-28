param([string]$VenvDir = (Join-Path $PSScriptRoot "venv"))
$ErrorActionPreference = "Stop"
$Python = Join-Path $VenvDir "Scripts\python.exe"
$Marker = Join-Path $VenvDir ".limon-extras"
if (-not (Test-Path -LiteralPath $Python) -or -not (Test-Path -LiteralPath $Marker)) {
    throw "Limon environment not found. Specify the correct directory with -VenvDir."
}
$Scripts = (Resolve-Path -LiteralPath (Join-Path $VenvDir "Scripts")).Path
& $Python -m pip uninstall -y limon
if ($LASTEXITCODE -ne 0) { throw "Package removal failed." }
Remove-Item -LiteralPath $Marker
$UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
$Entries = @($UserPath -split ";" | Where-Object { $_ -and $_ -ne $Scripts })
[Environment]::SetEnvironmentVariable("Path", ($Entries -join ";"), "User")
Write-Host "Limon was removed. The virtual environment and user settings were preserved."
