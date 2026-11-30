# Portable Stage B development setup

Spring and Python serving have no dependency on a particular user's private acceptance JSON, Windows home directory or retained checkpoint. The local acceptance runner optionally translates a private JSON into child-process environment variables; neither application reads that JSON. Spring uses its standard external datasource configuration. The runner locates Java through `JAVA_HOME` or `PATH`; native paths come from the operator, `sys.executable` and the checkout location.

The [safe environment reference](../../../../server/.env.stage-b.example) contains no passwords or tokens. It is documentation, not an automatically loaded `.env` file. Export values through your shell, IDE, container or secret manager. Do not commit a filled copy. Existing repository defaults are legacy development defaults: supply your own credentials explicitly.

## Fresh PostgreSQL initialization for a new developer

Use Java21, Python with the dependencies in `de/gold_serving/requirements.txt`, Maven wrapper, and your own supported local PostgreSQL installation. The physical acceptance environment used PostgreSQL18.3 and CH24.3.18.7. Existing Realtime/Control setup remains under its existing documentation; it is not required for historical serving.

For a **new, empty development database you own**, PostgreSQL's client commands can create a dedicated login and database. Replace `bootstrap_role` with your installation's existing administrator. Both password prompts are interactive; no password literal enters shell history:

```text
createuser --host=127.0.0.1 --port=5432 --username=bootstrap_role --pwprompt traffic_app
createdb --host=127.0.0.1 --port=5432 --username=bootstrap_role --owner=traffic_app traffic
```

If your database already exists, skip creation and use its approved configuration. Do not reset, recreate or clean an existing database. These fresh-development instructions are never executed against the owner's acceptance database.

Set `SPRING_DATASOURCE_URL`, `SPRING_DATASOURCE_USERNAME`, `SPRING_DATASOURCE_PASSWORD`, `APP_SECURITY_ADMIN_USERNAME` and `APP_SECURITY_ADMIN_PASSWORD` with your own values. For example, PowerShell can prompt without echoing or putting a password literal into command history:

```powershell
$env:SPRING_DATASOURCE_URL = 'jdbc:postgresql://127.0.0.1:5432/traffic'
$env:SPRING_DATASOURCE_USERNAME = 'traffic_app'
$stageBDatabaseSecret = Read-Host 'Your development database password' -AsSecureString
$env:SPRING_DATASOURCE_PASSWORD = [Net.NetworkCredential]::new('', $stageBDatabaseSecret).Password
$stageBDatabaseSecret.Dispose()
$env:APP_SECURITY_ADMIN_USERNAME = 'admin'
$stageBAdminSecret = Read-Host 'Choose an ADMIN password for this new development DB' -AsSecureString
$env:APP_SECURITY_ADMIN_PASSWORD = [Net.NetworkCredential]::new('', $stageBAdminSecret).Password
$stageBAdminSecret.Dispose()
$env:SERVER_PORT = '8081'
$env:APP_GOLD_SERVING_ENABLED = 'false'
$env:APP_CONTROL_COMMAND_DOMAIN_ENABLED = 'false'
$env:APP_CONTROL_OBSERVATION_CONFIRMATION_ENABLED = 'false'
$env:APP_CONTROL_COMPATIBILITY_ADAPTERS_ENABLED = 'false'
$env:SPRING_JPA_HIBERNATE_DDL_AUTO = 'update'
```

For Bash, use `read -rs SPRING_DATASOURCE_PASSWORD` and `export SPRING_DATASOURCE_PASSWORD`, and likewise for the chosen ADMIN secret. Use environment/secret-manager injection in automated deployments; do not hard-code credentials in command arguments or committed files.

With your new empty database only, launch Spring once. Existing Hibernate mappings initialize tables under `update`; the existing ADMIN seeder inserts the chosen account only when absent. This is development initialization, not a production migration strategy. Stop after successful initialization, then use `SPRING_JPA_HIBERNATE_DDL_AUTO=validate` for subsequent historical serving. The owner's acceptance runner always uses `validate`, checks the existing ADMIN row first and forces PostgreSQL connections read-only; it does not initialize or seed the existing database.

Build/run from `server/`:

```text
java -version
# PowerShell/Windows:
.\mvnw.cmd -DskipTests package
java -jar target/server-0.0.1-SNAPSHOT.jar
# Bash/Linux/macOS: use ./mvnw -DskipTests package, then the same java command.
```

Set `JAVA_HOME` to your own Java21 JDK or put its `bin` directory on `PATH`. No fixed JDK installation path is required. No new test run is needed merely to package an already-verified source revision.

## Configure historical Gold serving

From the checkout root install `python -m pip install -r de/gold_serving/requirements.txt` in your own virtual environment. Prepare an operator-owned registry using paths and ClickHouse endpoints for **your own** valid Stage A authorities. Every entry must match its allocation marker, canonical run identity, live runtime binding, physical target and applicable source evidence. The format/validation is implemented in `de/gold_serving/registry.py`; the API accepts no caller-supplied path, SQL, database or namespace.

An operator can initially use a private registry containing `{"version":1,"entries":[]}` to verify startup and an empty catalog. This provides no Gold data or physical coverage claim. Viewing history requires actual pre-existing Stage A authorities/physical rows. The owner's retained artifacts are local acceptance evidence, not a prerequisite shipped to other developers, and must not be copied into Git or regenerated to satisfy startup.

Set `GOLD_SERVING_REGISTRY_FILE` to your own registry path and configure SELECT-only ClickHouse credentials through the registry's named environment references. Set separate private `GOLD_SERVING_INTERNAL_TOKEN` and `GOLD_SERVING_CURSOR_KEY` values of at least32 bytes; share only the internal token between Spring and Python. Python generates no accounts or tables. For example, capture generated secrets into variables without displaying them:

```powershell
$env:GOLD_SERVING_INTERNAL_TOKEN = python -c 'import secrets; print(secrets.token_hex(32))'
$env:GOLD_SERVING_CURSOR_KEY = python -c 'import secrets; print(secrets.token_hex(32))'
```

Run `python -m de.gold_serving.main` from the root in an environment with the registry/credentials. It binds127.0.0.1:18095, one worker, with the approved startup/runtime memory guards. Run Spring with the same internal token, your external datasource variables, `APP_GOLD_SERVING_ENABLED=true`, `APP_GOLD_SERVING_BASE_URL=http://127.0.0.1:18095`, `SERVER_PORT=8081` and Hibernate `validate`. Both processes must inherit the intended environment; separate terminals do not automatically share variables set in one terminal.

Historical discovery/readiness and `/api/analytics/v1` work without SUMO, Kafka, materializers, Projector or Orion. An absent Gold dataset yields an empty catalog; unavailable registered dependencies yield explicit errors. Do not require a live simulation to view existing history.

## Local acceptance helper versus application runtime

`scripts/run_stage_b_retained_acceptance.py` is an optional finite verifier for the retained example, not an application startup prerequisite. Its `--connection-file` accepts an operator-selected private JSON with standard datasource keys and optional existing ADMIN credentials. Nothing in Spring or Python serving requires that Windows file or its location. Other developers normally configure their own environment directly.

The helper derives checkout-relative paths and resolves Java through `JAVA_HOME`/`PATH`. Docker's current context is used unless `STAGE_B_DOCKER_CONTEXT` explicitly selects your own context; no Desktop-specific context is required. Applications themselves need no Docker CLI. Local retained setup scripts deliberately target the approved retained example; they are not universal data installers. No dataset, checkpoint, secret or absolute user-specific path is bundled into the runtime or the safe example. No portability change is made to Realtime components or shared contracts.
