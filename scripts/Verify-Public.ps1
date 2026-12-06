param(
    [string] $PackageRoot = "",
    [string] $OutputRoot = "runtime\verification"
)

$ErrorActionPreference = "Stop"
Push-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
try {
    $env:PYTHONUTF8 = "1"
    if (-not $PackageRoot) {
        if ($env:O2_PACKAGE_ROOT) {
            $PackageRoot = $env:O2_PACKAGE_ROOT
        } elseif (Test-Path "runtime\O2_AI商品审核官_资料包") {
            $PackageRoot = "runtime\O2_AI商品审核官_资料包"
        } elseif (Test-Path "..\shein-o2-audit\runtime\O2_AI商品审核官_资料包") {
            $PackageRoot = "..\shein-o2-audit\runtime\O2_AI商品审核官_资料包"
        } else {
            throw "未找到官方资料包，请通过 -PackageRoot 或环境变量 O2_PACKAGE_ROOT 指定。"
        }
    }

    $Sample = Join-Path $PackageRoot "04_最小对接样例"
    $Dev = Join-Path $PackageRoot "03_公开开发集"
    $RunDir = Join-Path $OutputRoot (Get-Date -Format "yyyyMMdd-HHmmss-fff")
    $null = New-Item -ItemType Directory -Path $RunDir -Force

    function Invoke-Py {
        uv run --no-sync python @args
        if ($LASTEXITCODE -ne 0) { throw "Python command failed with exit code $LASTEXITCODE" }
    }

    Invoke-Py -m o2audit_v2 build --rules "$Sample\rules.jsonl" --config "$Sample\config.json" --out "$RunDir\artifacts"
    Invoke-Py -m o2audit_v2 infer --input "$Dev\inputs\audit_inputs.jsonl" --artifacts "$RunDir\artifacts" --out "$RunDir\predictions.jsonl"
    Invoke-Py -m o2audit_v2 evaluate --plugin conclusion --inputs "$Dev\inputs\audit_inputs.jsonl" --outputs "$RunDir\predictions.jsonl" --references "$Dev\references\audit_gold.jsonl" --out "$RunDir\conclusion.json"
    Invoke-Py -m o2audit_v2 evaluate --plugin evidence --inputs "$Dev\inputs\audit_inputs.jsonl" --outputs "$RunDir\predictions.jsonl" --references "$Dev\references\audit_gold.jsonl" --out "$RunDir\evidence.json"

    Write-Output "验证产物已写入：$RunDir"
} finally {
    Pop-Location
}
