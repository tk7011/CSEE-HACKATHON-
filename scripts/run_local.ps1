# One command to set up and start our service on Windows (PowerShell). From the repo folder:
#
#     .\scripts\run_local.ps1                      # install what is missing, then start on http://localhost:8000
#     .\scripts\run_local.ps1 -Solver stub         # placeholder solver (the basic plan), e.g. if the real one misbehaves
#     .\scripts\run_local.ps1 -Parser stub -SolveSeconds 30 -Port 8001
#     .\scripts\run_local.ps1 -SetupOnly           # install only
#
# If PowerShell refuses to run scripts: powershell -ExecutionPolicy Bypass -File .\scripts\run_local.ps1
# What it does: makes .venv (once), installs planner/requirements.txt (ortools) and service/requirements.txt (pypdf),
# reads OPENAI_API_KEY from .env if it is not set yet, sets PYTHONUTF8=1, then runs python service/server.py.
param(
    [ValidateSet("real", "stub")] [string]$Solver = "real",
    [ValidateSet("real", "stub")] [string]$Parser = "real",
    [int]$SolveSeconds = 60,
    [int]$Port = 8000,
    [switch]$SetupOnly
)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)   # the repo root, wherever the window was opened

# 1. Python 3.10+ (the "py" launcher first, it ignores the Microsoft Store stub)
$python = $null
$candidates = @(
    [pscustomobject]@{ Exe = "py"; Pre = @("-3") },
    [pscustomobject]@{ Exe = "python"; Pre = @() }
)
foreach ($candidate in $candidates) {
    if (-not (Get-Command $candidate.Exe -ErrorAction SilentlyContinue)) { continue }
    try {
        $pre = $candidate.Pre
        $ok = & $candidate.Exe @pre -c "import sys; print(sys.version_info >= (3, 10))" 2>$null
        if ($ok -eq "True") { $python = $candidate; break }
    } catch {}
}
if (-not $python) { Write-Error "Python 3.10 or newer not found. Install it from https://www.python.org/downloads/ (tick 'Add to PATH')." }

# 2. .venv and the requirements (pip skips what is already installed)
# Windows keeps the venv's python in Scripts\, PowerShell on macOS/Linux in bin/
$venvPython = Join-Path (Get-Location) $(if ($IsWindows -or $env:OS -eq "Windows_NT") { ".venv\Scripts\python.exe" } else { ".venv/bin/python" })
if (-not (Test-Path $venvPython)) {
    Write-Host "Creating .venv ..."
    $pre = $python.Pre
    & $python.Exe @pre -m venv .venv
    if ($LASTEXITCODE -ne 0) { Write-Error "Could not create .venv." }
}
Write-Host "Installing requirements (ortools, pypdf, ...) ..."
& $venvPython -m pip install --disable-pip-version-check -q -r planner/requirements.txt -r service/requirements.txt
if ($LASTEXITCODE -ne 0) { Write-Error "pip install failed (see above)." }
& $venvPython -c "import ortools, pypdf; print('ortools', ortools.__version__, '| pypdf', pypdf.__version__)"
if ($SetupOnly) { Write-Host "Setup done."; exit 0 }

# 3. Settings for this window only
if (-not $env:OPENAI_API_KEY -and (Test-Path ".env")) {
    foreach ($line in Get-Content ".env") {
        if ($line -match '^\s*OPENAI_API_KEY\s*=\s*"?([^"\s]+)"?\s*$') { $env:OPENAI_API_KEY = $Matches[1] }
    }
}
if (-not $env:OPENAI_API_KEY) { Write-Warning "OPENAI_API_KEY is not set (nor in .env): the real parser cannot call OpenAI." }
$env:PYTHONUTF8 = "1"
$env:SOLVER = $Solver
$env:PARSER = $Parser
$env:SOLVE_TIME_LIMIT_S = "$SolveSeconds"
$env:PORT = "$Port"

# 4. Start (Ctrl+C stops it)
Write-Host "Starting on http://localhost:$Port  (SOLVER=$Solver, PARSER=$Parser, $SolveSeconds s per solve)"
& $venvPython service/server.py
