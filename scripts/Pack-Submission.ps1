param(
    [string] $PackageRoot = "",
    [string] $DeliveryDir = "",
    [switch] $SkipDeliver,
    [string] $OutputZip = "runtime\submission\o2-audit-v2-submission.zip"
)

# ASCII source is intentional: Windows PowerShell 5.1 can read this without a BOM.
$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $ProjectRoot
try {
    $env:PYTHONUTF8 = "1"
    if (-not $DeliveryDir) {
        if ($SkipDeliver) { throw "-SkipDeliver requires -DeliveryDir." }
        $DeliveryDir = Join-Path "runtime\submission" ("delivery-" + (Get-Date -Format "yyyyMMdd-HHmmss-fff"))
    }
    if (-not $SkipDeliver) {
        if (-not $PackageRoot) { $PackageRoot = $env:O2_PACKAGE_ROOT }
        if (-not $PackageRoot) { throw "Set O2_PACKAGE_ROOT or pass -PackageRoot." }
        uv run --no-sync python -m o2audit_v2 deliver --package-root $PackageRoot --out $DeliveryDir
        if ($LASTEXITCODE -ne 0) { throw "Delivery failed (exit $LASTEXITCODE). No ZIP published." }
    }
    uv run --no-sync python -m o2audit_v2.build.delivery --source $ProjectRoot --delivery $DeliveryDir --zip $OutputZip
    if ($LASTEXITCODE -ne 0) { throw "ZIP validation failed (exit $LASTEXITCODE)." }
    Write-Host "Submission ready. Safety, completeness and CRC checks passed."
    Write-Host "Delivery: $DeliveryDir"
    Write-Host "ZIP: $OutputZip"
} finally {
    Pop-Location
}
