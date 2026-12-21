$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot -Parent
Push-Location $repo
try {
    $python = Join-Path $repo 'Visualize\.venv\Scripts\python.exe'
    if (!(Test-Path -LiteralPath $python)) { throw 'Create Visualize/.venv and install requirements first.' }
    foreach ($dir in @('kafka','de/kafka_raw_v1','de/bronze_v1','de/silver_v1','de/gold_v1','visualize/runs')) {
        New-Item -ItemType Directory -Force -Path (Join-Path $repo "demo_runtime/$dir") | Out-Null
    }
    & $python scripts/init_demo_registry.py
    if ($LASTEXITCODE -ne 0) { throw 'Cannot initialize demo run registry.' }
    # Docker Desktop can retain a healthy database process after losing its
    # network endpoint. A local /ping healthcheck does not detect this state.
    & docker compose -f docker-compose.yml -f docker-compose.demo.yml --profile v1-raw --profile v1-bronze --profile v1-silver --profile v1-gold up -d --wait clickhouse
    if ($LASTEXITCODE -ne 0) { throw 'Demo ClickHouse startup failed.' }
    $info = (& docker inspect de-clickhouse | ConvertFrom-Json)[0]
    $networkName = $info.HostConfig.NetworkMode
    $endpoint = $info.NetworkSettings.Networks.PSObject.Properties[$networkName]
    $httpPorts = @($info.NetworkSettings.Ports.'8123/tcp')
    if (!$endpoint -or !$endpoint.Value.EndpointID -or !$httpPorts.Count -or !$httpPorts[0]) {
        Write-Host 'Restoring ClickHouse network endpoint and published HTTP port (data volume preserved)'
        & docker compose -f docker-compose.yml -f docker-compose.demo.yml --profile v1-raw --profile v1-bronze --profile v1-silver --profile v1-gold up -d --no-deps --force-recreate --wait clickhouse
        if ($LASTEXITCODE -ne 0) { throw 'Cannot restore ClickHouse Docker networking and published port.' }
    }
    & docker compose -f docker-compose.yml -f docker-compose.demo.yml --profile v1-raw --profile v1-bronze --profile v1-silver --profile v1-gold up -d --build
    if ($LASTEXITCODE -ne 0) { throw 'Demo stack startup failed. Inspect Docker logs.' }
} finally { Pop-Location }
