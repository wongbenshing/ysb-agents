# Daily Hindsight digest entry point for Windows Task Scheduler.
# Calls the Python pipeline and logs to a timestamped file next to this script.

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$log = Join-Path $here ("run_" + $stamp + ".log")

try {
    python (Join-Path $here "daily_digest.py") 2>&1 | Out-File -FilePath $log -Encoding utf8
} catch {
    $_ | Out-File -FilePath $log -Append -Encoding utf8
    exit 1
}
