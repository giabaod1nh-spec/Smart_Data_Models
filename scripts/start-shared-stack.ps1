$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path $PSScriptRoot -Parent
$raw = & docker inspect orion-projector-v1
if ($LASTEXITCODE -ne 0) { throw 'Start the original Docker stack first.' }
$container = ($raw | ConvertFrom-Json)[0]
$project = $container.Config.Labels.'com.docker.compose.project'
$originalRoot = $container.Config.Labels.'com.docker.compose.project.working_dir'
$originalCompose = Join-Path $originalRoot 'docker-compose.yml'
if (!$project -or !(Test-Path -LiteralPath $originalCompose)) { throw 'Cannot locate the existing Compose project.' }
$previous = $env:AI_EXPERIMENT_ROOT
try {
    $env:AI_EXPERIMENT_ROOT = $repoRoot
    & docker compose -p $project -f $originalCompose -f (Join-Path $repoRoot 'docker-compose.shared-ai.yml') `
        --profile v1-raw --profile v1-bronze --profile v1-silver --profile v1-gold `
        up -d --no-deps --no-build de-silver-processor de-gold-runtime
    if ($LASTEXITCODE -ne 0) { throw "Shared processor update failed: $LASTEXITCODE" }
} finally { $env:AI_EXPERIMENT_ROOT = $previous }
