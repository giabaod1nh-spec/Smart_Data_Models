$urls = @(
  'http://localhost:1026/version',
  'http://localhost:8123/ping',
  'http://localhost:8097/ready',
  'http://localhost:8098/ready',
  'http://localhost:8094/health',
  'http://localhost:8095/ready',
  'http://localhost:8096/ready',
  'http://localhost:8081/api/system/health'
)
foreach ($url in $urls) {
  try { "$url -> $((Invoke-WebRequest $url -UseBasicParsing).StatusCode)" }
  catch { "$url -> FAIL: $($_.Exception.Message)" }
}

# Optional data availability is distinct from process readiness. No result is a
# valid idle state; 204 means no registered run, not service failure.
try {
  $contextResponse = Invoke-WebRequest 'http://localhost:8094/current-run' -UseBasicParsing
  if ($contextResponse.StatusCode -eq 204) { 'Realtime availability -> IDLE (no registered run)' }
  else {
    $runContext = $contextResponse.Content | ConvertFrom-Json
    "Realtime availability -> $($runContext.projectionStatus); lifecycle=$($runContext.status); run=$($runContext.simulationRunId)"
  }
} catch { "Realtime availability -> UNAVAILABLE: $($_.Exception.Message)" }
try {
  $goldHealth = Invoke-RestMethod 'http://localhost:8096/health'
  "Gold process -> $($goldHealth.state); analytical job=$($goldHealth.analytics_job.state). No publication does not imply a failed process."
} catch { "Gold process -> UNAVAILABLE: $($_.Exception.Message)" }
