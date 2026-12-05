param(
    [int] $Port = 8876,
    [string] $RuntimeDir = "runtime",
    [string] $PackageRoot = ""
)

$ErrorActionPreference = "Stop"
Push-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
try {
    $env:PYTHONUTF8 = "1"
    if ($PackageRoot) {
        $env:O2_PACKAGE_ROOT = $PackageRoot
    }
    if (-not (Test-Path ".venv")) {
        uv sync --python 3.12
        if ($LASTEXITCODE -ne 0) { throw "uv sync failed" }
    }
    Write-Host "启动 SHEIN O2 工作台：http://127.0.0.1:$Port"
    uv run --no-sync python -m o2audit_v2 serve --port $Port --runtime $RuntimeDir
} finally {
    Pop-Location
}
