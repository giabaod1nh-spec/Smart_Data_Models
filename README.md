# Smart Traffic System — Local demo

Tài liệu này mô tả cách chạy demo V1 trên Windows, đối chiếu working tree ngày 2026-12-17.

Mục lục hiện hành nằm ở [docs/shared/README.md](docs/shared/README.md). Xem [kiến trúc V1](docs/shared/SYSTEM_ARCHITECTURE.md), [đặc tả AI](AI_Control_Traffic_Light/TRAINING_OVERVIEW.md), [OpenAPI Research](contracts/analytics-api-v1.openapi.yaml) và [hợp đồng tích hợp](docs/shared/V1_INTEGRATION_COMPLETION.md).

~~~text
SUMO/TraCI → Python snapshot + durable outbox → Kafka
  → Orion Projector → FIWARE Orion → Spring Server → React Dashboard

Kafka traffic.observations.v1 → Raw V1 → Bronze V1 → Silver → Gold publications
  → Spring Analytics API → React Dashboard
~~~

Dashboard gọi Spring cho API ứng dụng, analytics và control mutations. Vite development còn proxy `/live`, `/ws` và `/rl` tới Python 9090 cho live telemetry và trạng thái agent. Kafka vận chuyển observations, còn control đi qua Spring/Python về TraCI. Projector giữ current state trong Orion và lịch sử được xử lý qua Raw/Bronze/Silver/Gold.

## 1. Cần cài trước

| Thành phần | Mục đích | Kiểm tra |
|---|---|---|
| Docker Desktop + Compose v2 | Kafka, Orion, MongoDB, ClickHouse và DE processors | docker version |
| Git | lấy source | git --version |
| Java 21 (JDK) | Spring Server | java -version |
| PostgreSQL | database của Spring Server (traffic) | psql --version |
| Python 3.10+ | SUMO runner | py --version |
| Eclipse SUMO | mô phỏng và TraCI | kiểm tra SUMO_HOME |
| Node.js 20+ và pnpm (hoặc npm) | React/Vite Dashboard | node --version, pnpm --version |

Maven không cần cài riêng: project có server\mvnw.cmd. Maven Wrapper cần Internet ở lần chạy đầu để tải Maven.

## 2. Lấy source và chuẩn bị PostgreSQL

~~~powershell
git clone <repository-url>
Set-Location Smart_Data_Models
~~~

docker-compose.yml hiện không tạo PostgreSQL. Spring mặc định kết nối:

~~~text
host=localhost
port=5432
database=traffic
user=erp_user
password=123456
~~~

Tạo database/user bằng psql hoặc pgAdmin (nếu đã tồn tại thì giữ nguyên):

~~~powershell
psql -U postgres -c "CREATE USER erp_user WITH PASSWORD '123456';"
psql -U postgres -c "CREATE DATABASE traffic OWNER erp_user;"
~~~

Nếu PostgreSQL chạy bằng profile hoặc port khác, sửa biến môi trường/config local của Spring trước khi khởi động; không sửa docker-compose.yml để che lỗi kết nối.

## 3. Cài Python và SUMO

Đặt SUMO_HOME trỏ tới thư mục cài SUMO. Ví dụ:

~~~powershell
$env:SUMO_HOME = "C:\Program Files (x86)\Eclipse\Sumo"
$env:Path = "$env:SUMO_HOME\bin;$env:Path"
sumo --version
~~~

Tạo môi trường Python cho producer:

~~~powershell
Set-Location Visualize
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Set-Location ..
~~~

Nếu Python của máy là phiên bản khác, thay py -3.12 bằng phiên bản thực tế.

## 4. Cài Dashboard

~~~powershell
Set-Location frontend
corepack enable
pnpm install
Set-Location ..
~~~

Có thể dùng npm.cmd install nếu không dùng pnpm. frontend/.env.local để trống VITE_API_BASE_URL là đúng cho local: Vite proxy /api tới http://localhost:8085 và giữ session cookie.

## 5. Chạy toàn bộ luồng V1

Trên Windows, `task sumo` dùng FIXED mixed (tổng mục tiêu 4.800 xe/h). Sau khi
chạy xong 420 giây, giữ terminal mở đến khi thấy `Verified Gold LOS23`. Trong
Traffic Analytics, heatmap tự cập nhật theo mã lượt chạy. Chọn một ô để xem các làn.
Intersection Details hiển thị LOS toàn lượt của hướng đang chọn. Cần Spring mới chạy với profile analytics
và migration 012. Dùng `task sumo-normal` để chạy phân bố normal cũ, không thu
LOS mở rộng. `task sumo-ai` giữ điều khiển thích nghi. Xem [chi tiết LOS](de/los23/README.md).

Chạy từ repository root (thư mục chứa `Taskfile.yaml`). Mỗi lệnh `task spring`, `task sumo`, `task fe` dùng một terminal riêng.

~~~powershell
Set-Location D:\DO_AN_TTTN_v1\Smart_Data_Models
task stack
~~~

`task stack` dùng các profile hiện có `v1-raw,v1-bronze,v1-silver,v1-gold`.
Migration được chạy theo thứ tự 006/007 → 008/009 → 010/011 cùng bước provision tài khoản Gold, sau đó mới chạy Gold.
Các bảng lịch sử, Kafka offset và checkpoint hiện có được giữ lại.

~~~powershell
task spring
~~~

Spring dùng profile `local,analytics`, port **8085**, Projector **http://localhost:8094**.
PostgreSQL phải sẵn sàng theo phần 2. Chưa cần có run hoặc Gold publication để mở ứng dụng.

~~~powershell
task sumo
~~~

Task SUMO bật `--v1-observations --v1-publish --tccs-measurements --no-orion`,
Kafka host `localhost:29092`, tắt hai đường Kafka legacy. Danh sách ngã tư dùng
cấu hình topology hiện tại; không ép node A/B/C/D khi topology đã thay đổi.
Task giới hạn **420 simulation seconds**: warm-up **120 s**, đánh giá **[120,420) s**.
Đây là cấu hình thực nghiệm ngắn phục vụ quan sát, chưa phải thời gian warm-up đã hiệu chuẩn.
Biến môi trường `WARMUP_SEC`, nếu được đặt trước đó, vẫn ghi đè giá trị mặc định;
dùng `$env:WARMUP_SEC = "120"` trước `task sumo` để chọn rõ 120 s.
Với `--realtime`, tổng thời gian khoảng 7 phút hoặc lâu hơn nếu máy chậm.
Gold công bố cửa sổ 60 s đầu tiên **[120,180) s** khi Silver đã xác nhận đủ nhóm
message của capture; sau đó thêm cửa sổ khi run còn chạy. FE poll mỗi 15 giây,
vì vậy cửa sổ xuất hiện sau mốc mô phỏng và thời gian xử lý pipeline.
Trong Traffic analytics, dùng **Use active run · operational analysis** để chọn
run hiện tại. Mặc định OPERATIONAL_60; lựa chọn lịch sử đã chọn vẫn được giữ.

Bạn có thể chủ động dừng tại thời điểm mong muốn bằng Ctrl+C trong terminal SUMO.
Nếu đóng và thu thập cuối run thành công, STOPPED vẫn có kết quả Diagnostic và
Operational đến cutoff thực tế, bao gồm cửa sổ cuối ngắn hơn 60/300 s.
Nếu kill tiến trình hoặc mất kết nối trước khi chốt, INCOMPLETE vẫn cho xem phần
nguồn liên tục đã xác nhận; cửa sổ cuối/capture chưa chứng minh đủ bị loại ra.
Chọn DIAGNOSTIC để xem dữ liệu trước warm-up; dừng trước 120 s không có cửa sổ
Operational sau warm-up. KPI toàn chuyến cần TripInfo cuối run, nên chưa có sẽ
hiện N/A, không phải 0. Official vẫn đợi COMPLETE và đủ khoảng đánh giá đã khai
báo; dừng sớm không tự trở thành một thực nghiệm Official hoàn tất.
Thay đổi mặc định chỉ áp dụng cho run mới; manifest của run cũ không bị sửa.

~~~powershell
task fe
~~~

Dashboard: **http://localhost:5173**. Task dùng `npm.cmd` để tránh PowerShell chặn `npm.ps1`.
Có thể chạy trực tiếp trong frontend: `npm.cmd run dev`. Để trống `VITE_API_BASE_URL`
để dùng Vite proxy và session cookie. Tài khoản seed chỉ được tạo khi chưa tồn tại;
không ghi đè mật khẩu người dùng hiện có.

### Experiment checkout using an existing Docker stack

When the original checkout's Docker stack is already running, skip `task stack`
in this checkout: fixed container names and ports are shared. Stop the original
Spring, SUMO and frontend processes, then run `task spring`, `task sumo-shared`
and `task fe` from this checkout in separate terminals.

`task sumo-shared` discovers the existing Projector/Silver/Gold run mounts and
requires all three to use the same host directory. It sets `SUMO_ARTIFACT_ROOT`
for the child runtime, so manifests, the active-run registry and measurement
artifacts are visible to the existing consumers. This shares runtime data;
Docker processors still execute their existing images.
On Windows, `task sumo` uses this same shared-authority launcher. This prevents a
checkout-local producer from publishing records whose manifests are invisible to
the Docker consumers. `task sumo-shared` remains an explicit equivalent command.
`task stack-shared` reapplies this experiment's archive-reader mount to the
existing Silver/Gold containers if they have been recreated from the original
Compose file; it preserves their other mounts, images and persistent state.

To start directly with trained AI control, use `task sumo-ai` instead of
`task sumo-shared`. The default checkpoint directory is
`AI_Control_Traffic_Light/models`; set `RL_MODELS_DIR` to select another directory.
Each of A/B/C/D/M needs `.npz` and `.meta.json` with 73 inputs, two actions and
`observation_version=rl-v2-link-pcu`. Local checkpoint files are ignored by Git.
See [AI integration and validation](docs/shared/AI_V2_INTEGRATION.md).

### Full Fixed-Time / Adaptive comparison

Restart Spring (`task spring`) after updating the comparison code. Keep the
existing Docker stack and frontend running, and finish any other SUMO run first.

```powershell
Set-Location D:\DO_AN_TTTN_v1\Smart_Data_Models
task experiment:check
task experiment:pair
```

The first task validates configuration and checkpoints without starting SUMO.
The second runs **FIXED then ADAPTIVE**, each to **420 simulated seconds**, with
**120-second warm-up**, **0.01-second steps**, SUMO seed **42** and the same demand
configuration. Both run headless without realtime pacing. Do not change control
mode, demand or overlays through the UI during the pair.

The launcher refuses an outdated Spring comparison policy before starting either
simulation, saves the two run IDs and checkpoint hashes, waits for each OFFICIAL
publication, checks the comparison API and prints the exact Dashboard URL.
Evidence is under `Visualize/artifacts/official-comparisons/<timestamp>/`.
If publication waiting was interrupted, continue the saved pair with:

```powershell
.\Visualize\.venv\Scripts\python.exe scripts/run_official_comparison.py --resume Visualize/artifacts/official-comparisons/<timestamp>
```

Resume retains completed runs and starts only a not-yet-created member of that
pair. Interrupted runs are not overwritten or relabeled as complete. The pair can
take 20–45 minutes on this machine, plus publication time; actual time varies.
For a GUI Adaptive demonstration alone, use `task sumo-ai`.

After both simulations have completed, collect results without permitting any
new simulation with:

```powershell
.\Visualize\.venv\Scripts\python.exe scripts/run_official_comparison.py --resume Visualize/artifacts/official-comparisons/<timestamp> --results-only
```

The launcher signs in again once if an analytics GET returns 401 after a long
simulation. Failed credentials still stop explicitly; control mutations are never
automatically replayed. Set `TRAFFIC_USERNAME`/`TRAFFIC_PASSWORD` when the local
account differs from the demo defaults. Credentials are not saved in evidence.

## 6. Quyền ClickHouse của Gold

Migration chạy bằng tài khoản migration hiện có; ba runtime account được provision
bằng `CREATE USER IF NOT EXISTS`, không đổi password hay revoke quyền account cũ:

- `gold_core_reader`: SELECT các nguồn V1 cần đọc, không INSERT/DDL.
- `gold_analytics_writer`: SELECT nguồn/phụ thuộc view; INSERT chỉ hai bảng
  `gold_analytics_rows_v1` và `gold_analytics_publications_v1`.
- `gold_dashboard_reader`: SELECT các kết quả và phụ thuộc SQL view; không INSERT/DDL.

Biến môi trường tùy chọn trong terminal chạy `task stack`:
`GOLD_SOURCE_CLICKHOUSE_USER/PASSWORD`, `GOLD_ANALYTICS_WRITER_USER/PASSWORD`,
`GOLD_SERVING_CLICKHOUSE_USER/PASSWORD`. Nếu đổi credential phục vụ Spring,
đặt cùng biến `GOLD_SERVING_CLICKHOUSE_*` trong terminal chạy `task spring`.
Password mặc định rỗng chỉ theo cấu hình local hiện có; account đã tồn tại cần
credential khớp, migration không tự xoay password. Không cấp quyền ghi cho source reader.

## 7. Dữ liệu xuất hiện khi nào

Realtime: SUMO → V1 Outbox → Kafka → Projector → Orion → Spring → Dashboard.
Luồng TraCI WebSocket cung cấp telemetry trực tiếp có run ID. Không chờ warm-up hay Gold.

Analytics: Kafka → Raw → Bronze → Silver → Gold cùng owner runtime → publication → Spring.
Gold tự phát hiện run, có thể công bố acknowledged operational prefix trong khi run chưa hoàn tất. OFFICIAL cần điều kiện final lifecycle và Silver terminal completeness cùng khoảng đánh giá đã khai báo. Kết quả được materialize rồi công bố qua publication barrier. Không cần
chạy CLI `--materialize-run` trong workflow bình thường. Official/Diagnostic/Operational
được chọn riêng; run ngắn không được dùng Diagnostic thay Official một cách ngầm định.

Operations hiển thị run hiện tại độc lập với run lịch sử. Analytics/Experiments giữ
run đã chọn khi run mới khởi động; catalog và publication được poll mỗi 15 giây.
Legacy Gold routes mặc định tắt bằng `app.analytics.legacy-enabled=false`; không xóa bảng cũ.

## 8. Kiểm tra thủ công khi bạn muốn chạy

~~~powershell
task check
~~~

Địa chỉ: TraCI 9090; Projector 8094; Raw V1 8097; Bronze V1 8098;
Silver 8095; Gold 8096; Orion 1026; ClickHouse 8123; Spring 8085; frontend 5173.
`/current-run` trả 204 khi chưa có run, 200 kèm availability khi đã đăng ký,
503 khi không đọc được authority. Gold readiness không đòi phải có publication.

Hợp đồng API, nguồn từng field, trạng thái job, audit legacy và **20 tình huống
xác minh thủ công**: [V1 integration completion](docs/shared/V1_INTEGRATION_COMPLETION.md).
Các kết quả kiểm tra đã có được ghi theo từng mốc trong [AI integration evidence](docs/shared/AI_V2_INTEGRATION.md) và [Gold memory runbook](de/clickhouse/README.memory.md). Lần cập nhật tài liệu ngày 2026-12-17 chỉ đối chiếu nguồn, spec và liên kết, không thực thi test/build/migration/simulation mới.

## 9. Phạm vi bàn giao hiện tại

Working tree được rà soát còn có file untracked cần được đưa vào cùng bản bàn giao, gồm migration 011, XML giới hạn RAM ClickHouse, `ResearchGoldSql.java` và acceptance helpers. Tài liệu này không tự stage/commit những file đó. Checkpoint `.npz`/`.meta.json` được cấp riêng theo observation `rl-v2-link-pcu`, 73 đầu vào và 2 hành động. Lưu hashes và source revision để tái lập thực nghiệm. Một cặp OFFICIAL tương thích không đủ để kết luận policy vượt trội trên mọi seed/scenario.
