param(
    [ValidateSet('FIXED', 'ADAPTIVE')][string]$ControlMode = 'FIXED',
    [double]$MaxSimTime = 420,
    [switch]$Headless,
    [switch]$Fast,
    [string]$ModelsDir = $env:RL_MODELS_DIR,
    [string]$RunId
)
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path $PSScriptRoot -Parent
$visualizeRoot = Join-Path $repoRoot 'Visualize'
$python = Join-Path $visualizeRoot '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) { throw "Create the Python environment in $visualizeRoot first." }

# All three consumers must read the same manifest and live-run registry authority.
$runRoots = foreach ($container in @('orion-projector-v1', 'de-silver-processor', 'de-gold-runtime')) {
    $raw = & docker inspect $container
    if ($LASTEXITCODE -ne 0) { throw "Cannot inspect $container. Start the existing Docker stack first." }
    $info = $raw | ConvertFrom-Json
    if (!$info[0].State.Running) { throw "$container is not running." }
    $mount = @($info[0].Mounts | Where-Object { $_.Destination -eq '/app/Visualize/artifacts/runs' })
    if ($mount.Count -ne 1 -or $mount[0].Type -ne 'bind') { throw "$container needs a host bind mount for run artifacts." }
    $mount[0].Source
}
$distinctRoots = @($runRoots | Sort-Object -Unique)
if ($distinctRoots.Count -ne 1) { throw 'Projector, Silver and Gold do not share the same run directory.' }
$sharedRuns = [IO.Path]::GetFullPath($distinctRoots[0])
if (!(Test-Path -LiteralPath $sharedRuns -PathType Container)) { throw "Shared run directory is unavailable: $sharedRuns" }
if ([IO.Path]::GetFileName($sharedRuns.TrimEnd('\', '/')) -ne 'runs') { throw "Unexpected run mount: $sharedRuns" }
if ($ModelsDir) { $ModelsDir = [IO.Path]::GetFullPath($ModelsDir) }
else { $ModelsDir = Join-Path $repoRoot 'AI_Control_Traffic_Light\models' }
if ($ControlMode -eq 'ADAPTIVE') {
    foreach ($agent in @('A', 'B', 'C', 'D', 'M')) {
        foreach ($extension in @('npz', 'meta.json')) {
            if (!(Test-Path -LiteralPath (Join-Path $ModelsDir "agent_$agent.$extension"))) {
                throw "Missing trained checkpoint agent_$agent.$extension in $ModelsDir. Set RL_MODELS_DIR."
            }
        }
    }
}
$settings = @{
    SUMO_ARTIFACT_ROOT = Split-Path $sharedRuns -Parent
    RL_MODELS_DIR = $ModelsDir
    KAFKA_BOOTSTRAP_SERVERS = 'localhost:29092'
    KAFKA_OUTBOX_ENABLED = 'false'
    KAFKA_PUBLISH_ENABLED = 'false'
}
$previous = @{}
foreach ($key in $settings.Keys) {
    $previous[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
    [Environment]::SetEnvironmentVariable($key, $settings[$key], 'Process')
}
$runnerArgs = @('-m', 'app.traci_runner', '--no-orion', '--v1-observations', '--v1-publish',
    '--tccs-measurements', '--max-sim-time', "$MaxSimTime", '--control-mode', $ControlMode, '--log-level', 'INFO')
if ($RunId) { $runnerArgs += @('--simulation-run-id', $RunId) }
if ($Headless) { $runnerArgs += '--no-gui' } else { $runnerArgs += '--gui' }
if (!$Fast) { $runnerArgs += '--realtime' }
Write-Host "Using shared run authority: $sharedRuns"
Write-Host "Control mode: $ControlMode; checkpoints: $ModelsDir"
Push-Location $visualizeRoot
try {
    & $python @runnerArgs
    if ($LASTEXITCODE -ne 0) { throw "SUMO exited with code $LASTEXITCODE" }
} finally {
    Pop-Location
    foreach ($key in $previous.Keys) { [Environment]::SetEnvironmentVariable($key, $previous[$key], 'Process') }
}
