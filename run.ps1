# BrainHub 中枢 + bh CLI equivalent entry (Windows PowerShell 5.1+, ASCII only)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$py = if ($env:PYTHON) { $env:PYTHON } else {
    Join-Path $env:USERPROFILE '.workbuddy\binaries\python\versions\3.13.12\python.exe'
}
if ($args.Count -gt 0 -and $args[0] -eq 'bh') {
    & $py (Join-Path $root 'scripts\bh.py') @($args[1..($args.Count - 1)])
    exit $LASTEXITCODE
}
& $py (Join-Path $root 'gates\run_gates.py') @args
exit $LASTEXITCODE
