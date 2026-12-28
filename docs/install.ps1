param(
    [string]$Extras = $(if ($env:LIMON_EXTRAS) { $env:LIMON_EXTRAS } else { "all" }),
    [string]$VenvDir = (Join-Path $(if ($env:LIMON_HOME) { $env:LIMON_HOME } else { Join-Path $HOME ".limon" }) "venv"),
    [switch]$NoVenv
)
$ErrorActionPreference = "Stop"
$Python = $null
$Prefix = @()
foreach ($Candidate in @("py", "python", "python3")) {
    if (-not (Get-Command $Candidate -ErrorAction SilentlyContinue)) { continue }
    $ArgsPrefix = @()
    if ($Candidate -eq "py") { $ArgsPrefix = @("-3") }
    & $Candidate @ArgsPrefix -c "import sys; sys.exit(sys.version_info < (3, 9))"
    if ($LASTEXITCODE -eq 0) { $Python = $Candidate; $Prefix = $ArgsPrefix; break }
}
if (-not $Python) { throw "Python 3.9+ is required." }
$TempDir = $null
try {
    $Source = $null
    $LocalSource = if ($PSScriptRoot) { Split-Path -Parent $PSScriptRoot } else { $null }
    if ($LocalSource -and (Test-Path (Join-Path $LocalSource "pyproject.toml"))) {
        $Source = $LocalSource
    } else {
        if (-not (Get-Command git -ErrorAction SilentlyContinue)) { throw "Git is required." }
        $Release = Invoke-RestMethod -Uri "https://api.github.com/repos/horoslinux/limon/releases/latest" -Headers @{"User-Agent" = "limon-installer"}
        if ($Release.tag_name -notmatch '^v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$') {
            throw "No valid stable release tag was found."
        }
        $TempDir = Join-Path ([IO.Path]::GetTempPath()) ("limon-" + [guid]::NewGuid().ToString())
        New-Item -ItemType Directory -Path $TempDir | Out-Null
        $Source = Join-Path $TempDir "source"
        & git clone --depth 1 --branch $Release.tag_name https://github.com/horoslinux/limon.git $Source
        if ($LASTEXITCODE -ne 0) { throw "Could not download the repository." }
    }
    if (-not $NoVenv) {
        & $Python @Prefix -m venv $VenvDir
        if ($LASTEXITCODE -ne 0) { throw "Could not create the virtual environment." }
        $VenvDir = (Resolve-Path $VenvDir).Path
        $Python = Join-Path $VenvDir "Scripts\python.exe"
        $Prefix = @()
    }
    $Spec = $Source
    if ($Extras) { $Spec = "${Source}[$Extras]" }
    & $Python @Prefix -m pip install --upgrade $Spec
    if ($LASTEXITCODE -ne 0) { throw "Package installation failed." }
    if (-not $NoVenv) {
        [IO.File]::WriteAllText((Join-Path $VenvDir ".limon-extras"), $Extras)
        $InstallHome = Split-Path -Parent $VenvDir
        Copy-Item -LiteralPath (Join-Path $Source "docs/uninstall.ps1") -Destination (Join-Path $InstallHome "uninstall.ps1") -Force
        # Add the environment's Scripts directory to PATH.
        $Scripts = Join-Path $VenvDir "Scripts"
        $UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
        $Entries = @($UserPath -split ";" | Where-Object { $_ })
        if ($Entries -notcontains $Scripts) {
            [Environment]::SetEnvironmentVariable("Path", (($Entries + $Scripts) -join ";"), "User")
        }
    }
    Write-Host "Installation complete. Run limon config in a new terminal."
} finally {
    if ($TempDir -and (Test-Path -LiteralPath $TempDir)) {
        Remove-Item -LiteralPath $TempDir -Recurse -Force
    }
}
