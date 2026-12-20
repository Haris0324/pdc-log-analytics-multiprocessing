param(
    [switch]$Regenerate,
    [switch]$Benchmark
)

$ErrorActionPreference = "Stop"

function Invoke-ProjectPython {
    param([string[]]$Arguments)
    & python @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Python exited with code $LASTEXITCODE."
    }
}

Push-Location $PSScriptRoot
try {
    if ($Regenerate -or -not (Test-Path "data/access.tsv")) {
        Invoke-ProjectPython @("pdc_analytics.py", "generate", "--lines", "1000000", "--seed", "334")
    }
    Invoke-ProjectPython @("-m", "unittest", "-v")
    Invoke-ProjectPython @("pdc_analytics.py", "analyze", "--mode", "serial", "--output", "reports/serial.json")
    Invoke-ProjectPython @("pdc_analytics.py", "analyze", "--mode", "process", "--workers", "4", "--output", "reports/parallel.json")
    Invoke-ProjectPython @("pdc_analytics.py", "verify", "--workers", "4")
    if ($Benchmark) {
        Invoke-ProjectPython @("benchmark.py")
    }
}
finally {
    Pop-Location
}
