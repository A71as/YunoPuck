# Show history-backfill progress: games landed per season, failures, and the latest log lines.
# Run from the repo root:  powershell -File scripts\backfill_progress.ps1
$root = Join-Path $PSScriptRoot ".."
$pbp = Join-Path $root "lake\nhl\play_by_play"
$journal = Join-Path $root "lake\_journal"
$log = Join-Path $root "logs\backfill_history.log"

"Games landed per season:"
if (Test-Path $pbp) {
    $total = 0
    Get-ChildItem $pbp -Directory | Sort-Object Name | ForEach-Object {
        $n = (Get-ChildItem $_.FullName -Filter *.json -File).Count
        $total += $n
        "  {0}  {1,5}" -f ($_.Name -replace 'season=', ''), $n
    }
    "  total     {0,5}" -f $total
} else { "  (nothing landed yet)" }

$failed = 0
if (Test-Path $journal) {
    $failed = (Get-ChildItem $journal -Filter *.jsonl | Get-Content | Select-String '"status": "failed"').Count
}
"Failed game attempts in journals: $failed"
""
"Latest log lines ($log):"
if (Test-Path $log) { Get-Content $log -Tail 5 } else { "  (no log yet)" }
