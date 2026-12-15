# Smart Traffic System — Local demo (Ubuntu)

## Chạy nhanh

Sau khi cài Docker với Compose, JDK 21, SUMO và các thư viện ở mục 3–4, chạy từ thư mục gốc của repo.
Gõ đủ `./task` để dùng script của dự án. Trên Ubuntu, lệnh `task` có thể mở Taskwarrior và báo `No matches.`

~~~bash
./task demo
~~~

Lệnh khởi động Docker nếu cần, dùng lại container đang chạy và chờ MongoDB, Orion-LD,
Context Provider, Kafka và Projector V1 sẵn sàng. Lần đầu Docker cần tải image và
build Projector. Sau đó SUMO phát dữ liệu lên topic `traffic.observations.v1`.
Projector cập nhật Orion để Spring trả dữ liệu cho dashboard.

Mở http://localhost:5173 khi Spring khởi động xong. Trong **Intersections**, kiểm tra
thời gian mô phỏng có tăng. Trang **System** chỉ báo sức khỏe dịch vụ. Để kiểm tra
trực tiếp dữ liệu Projector, chạy `curl -fsS http://localhost:8094/current-run`.

- `./task demo --no-gui` chạy realtime mà không mở cửa sổ SUMO.
- `./task demo --offline` chạy thử không cần Docker, không gửi dữ liệu Kafka.
- Dừng phiên SUMO cũ trước khi chạy. Nếu Spring và Vite đang phục vụ dashboard,
  demo dùng lại hai tiến trình đó. Ctrl+C hoặc hết 420 giây mô phỏng chỉ dừng
  các tiến trình mà lệnh vừa mở. Các container Docker vẫn chạy để dùng chung.
  Nếu chỉ dùng cho demo, dừng chúng bằng
  `docker compose stop orion-projector-v1 kafka orion context-server mongo-db`.

Spring dùng H2 trong RAM cho đăng nhập, dữ liệu H2 mất khi dừng. Vite chuyển
`/api` tới Spring (8085) và `/live`, `/ws` tới SUMO (9090). Demo realtime không
khởi động ClickHouse và các bộ xử lý lịch sử cho **Traffic Analytics**.

Để chạy đầy đủ với PostgreSQL và Docker, chuẩn bị database ở mục 2 rồi chạy
`./task stack` trước. Mở ba terminal tại thư mục gốc, mỗi terminal chạy một lệnh.

~~~bash
./task spring
./task sumo
./task fe
~~~

## 1. Cần cài trước

| Thành phần | Mục đích | Kiểm tra |
|---|---|---|
| Docker Engine + Compose v2 | Kafka, Orion, MongoDB, ClickHouse và DE processors | docker version |
| Git | lấy source | git --version |
| Java 21 (JDK) | Spring Server | java -version |
| PostgreSQL | database của Spring Server (traffic) | psql --version |
| Python 3.10+ | SUMO runner | python3 --version |
| Eclipse SUMO | mô phỏng và TraCI | kiểm tra SUMO_HOME |
| Node.js 20.19+ (nhánh 20) hoặc 22.12+ và npm | React/Vite Dashboard | node --version, npm --version |

Cài nhanh các package cơ bản trên Ubuntu:

~~~bash
sudo apt update
sudo apt install -y git curl openjdk-21-jdk postgresql postgresql-client python3 python3-venv python3-pip
# SUMO (từ PPA chính thức để có bản mới):
sudo add-apt-repository ppa:sumo/stable
sudo apt update
sudo apt install -y sumo sumo-tools sumo-doc
~~~

Maven không cần cài riêng: project có `server/mvnw`. Maven Wrapper cần Internet ở lần chạy đầu để tải Maven.

## 2. Lấy source và chuẩn bị PostgreSQL

~~~bash
git clone <repository-url>
cd Smart_Data_Models
~~~

Chế độ đầy đủ dùng PostgreSQL trên `localhost:5432` với database `traffic`.
Docker Compose của dự án không tạo database này. Dùng tài khoản có quyền tạo bảng
trong database đó. Nếu thông tin đăng nhập khác cấu hình ở
`server/src/main/resources/application.properties`, đặt các biến sau trong terminal
chạy Spring. Lệnh `read -s` ẩn mật khẩu khi nhập.

~~~bash
read -rp 'Tài khoản PostgreSQL: ' SPRING_DATASOURCE_USERNAME
read -rsp 'Mật khẩu PostgreSQL: ' SPRING_DATASOURCE_PASSWORD
echo
export SPRING_DATASOURCE_USERNAME SPRING_DATASOURCE_PASSWORD
~~~

Có thể đặt thêm `SPRING_DATASOURCE_URL` nếu dùng địa chỉ database khác.

## 3. Cài Python và SUMO

Đặt SUMO_HOME trỏ tới thư mục cài SUMO. Với bản cài từ apt trên Ubuntu, thường là `/usr/share/sumo`:

~~~bash
export SUMO_HOME="/usr/share/sumo"
export PATH="$SUMO_HOME/bin:$PATH"
sumo --version
~~~

Có thể thêm hai dòng export vào `~/.bashrc` để không phải đặt lại mỗi lần mở terminal.

Tạo môi trường Python cho producer:

~~~bash
cd Visualize
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
cd ..
~~~

Nếu muốn dùng đúng Python 3.12, thay `python3` bằng `python3.12` (cài qua `sudo apt install python3.12 python3.12-venv` nếu chưa có).

## 4. Cài Dashboard

~~~bash
npm ci --prefix frontend
~~~

Để trống `VITE_API_BASE_URL` trong `frontend/.env.local` để dùng proxy của Vite.

## 5. Khởi động hạ tầng Docker

Từ root repository:

~~~bash
./task stack
docker compose ps
~~~

Lệnh bật các profile `v1-raw`, `v1-bronze`, `v1-silver`, `v1-gold`. Bronze chờ Raw
khởi tạo sổ theo dõi SQLite và báo sẵn sàng. Nếu Kafka còn nhiều sự kiện, lượt
xử lý đầu tiên của Bronze có thể mất vài phút. Silver chờ Bronze, Gold chờ Silver.
Các container migration và `kafka-init` kết thúc với `Exited (0)` là bình thường.

ClickHouse dùng tối đa 2 CPU và 800 MiB RAM. Mỗi truy vấn dùng tối đa 2 luồng
và 256 MiB bộ nhớ được ClickHouse theo dõi. Bronze, Silver và Gold mỗi dịch vụ
dùng tối đa 0,75 CPU. Khi có nhiều dữ liệu tồn, phần phân tích có thể chậm hơn
luồng realtime. Spring dùng profile `local` chờ tối đa 15 giây giữa các lần đọc
phản hồi Orion. Khởi động lại Spring để nhận thay đổi này.

Khi nâng cấp từ bản dùng thư mục trên máy, dừng các worker trước khi chạy
`./task stack` lần đầu bằng `docker compose --profile v1-gold stop -t 180 de-gold-runtime de-silver-processor de-bronze-v1 de-kafka-raw-v1`.
Migration nhập sổ Raw cũ từ `de/artifacts/kafka_raw_v1` vào volume
`v1-raw-ledger` khi volume trống và kiểm tra tính toàn vẹn trước khi sử dụng.
Sau đó bản trên máy chỉ là bản cũ. Bronze đọc volume ở chế độ chỉ đọc.
Giữ nguyên checkpoint Bronze trên máy vì Silver xác minh cả inode của tệp.

Kiểm tra nhanh:

~~~bash
docker compose --profile v1-raw --profile v1-bronze --profile v1-silver --profile v1-gold config --services
docker compose ps
curl -fsS http://localhost:8123/ping
curl -fsS http://localhost:8097/ready  # Raw
curl -fsS http://localhost:8098/ready  # Bronze
curl -fsS http://localhost:8095/ready  # Silver
curl -fsS http://localhost:8096/ready  # Gold
docker compose logs --no-color --tail 80 kafka
docker compose logs --no-color --tail 80 clickhouse
~~~

Chạy `docker compose ps -a` để kiểm tra cả các container migration đã thoát.

## 6. Lỗi ClickHouse hiện tại và cách xử lý

Thông báo:

~~~text
de-clickhouse: dependency clickhouse failed to start
~~~

không phải lỗi Kafka. Log thực tế của container hiện tại cho biết:

~~~text
CANNOT_PARSE_INPUT_ASSERTION_FAILED
TOO_MANY_UNEXPECTED_DATA_PARTS
broken part ... silver_processing_ledger
broken part ... silver_fact_signal_state
ExitCode=183, OOMKilled=false
~~~

Named volume smart_data_models_clickhouse-data còn các part MergeTree bị hỏng (thường do container bị dừng giữa lúc ghi). ClickHouse không thể attach bảng Silver nên healthcheck fail; các processor phụ thuộc vào ClickHouse cũng không thể chạy. Dòng smart-traffic-kafka Waiting chỉ là Kafka đang chờ healthcheck riêng, không phải nguyên nhân của exit 183.

### 6.1. Giữ dữ liệu hiện tại

Không chạy `docker compose down -v`, không xóa Kafka offset và không xóa `de/artifacts`. Hãy lưu log đầy đủ và chuyển volume cho người quản trị ClickHouse để detach/quarantine các part hỏng:

~~~bash
docker compose logs --no-color clickhouse > clickhouse-startup.log 2>&1
docker inspect de-clickhouse --format 'Status={{.State.Status}} ExitCode={{.State.ExitCode}} Health={{if .State.Health}}{{.State.Health.Status}}{{end}}'
~~~

Nếu dữ liệu trong volume là dữ liệu cần giữ, đây là nhánh phục hồi bắt buộc; không dùng nhánh reset demo bên dưới.

### 6.2. Tạo một demo sạch (MẤT dữ liệu ClickHouse hiện tại)

Chỉ dùng khi dữ liệu ClickHouse hiện tại có thể tái tạo từ Kafka và bạn chấp nhận mất toàn bộ Raw/Bronze/Silver/Gold trong volume. Trước hết dừng stack và xác nhận đúng project/volume:

~~~bash
docker compose --profile v1-gold stop
docker compose ls
docker volume inspect smart_data_models_clickhouse-data
docker volume inspect smart_data_models_v1-raw-ledger
~~~

Backup state file trước khi reset (đường dẫn đích nằm trong repo):

~~~bash
stamp=$(date +%Y%m%d-%H%M%S)
backup="$(pwd)/artifacts/demo-backup-$stamp"
mkdir -p "$backup"
docker compose --profile v1-gold cp de-kafka-raw-v1:/app/de/artifacts/kafka_raw_v1 "$backup/raw-volume" || exit 1
docker compose --profile v1-gold down
[ -d de/artifacts ] && mv de/artifacts "$backup/de-artifacts"
[ -d Visualize/artifacts ] && mv Visualize/artifacts "$backup/visualize-artifacts"
[ -d data/kafka ] && mv data/kafka "$backup/kafka"
mkdir -p de/artifacts Visualize/artifacts data/kafka
~~~

Sau khi kiểm tra backup, xóa đúng volume của project này rồi khởi động lại:

~~~bash
docker volume rm smart_data_models_clickhouse-data smart_data_models_v1-raw-ledger
./task stack
docker compose ps
~~~

Không dùng `docker compose down -v`: lệnh đó có thể xóa cả MongoDB và các volume khác. Sau reset, cần chạy một SUMO run mới để Raw → Gold có dữ liệu lại.

## 7. Chạy SUMO và phát telemetry Kafka

Chạy `./task sumo` từ thư mục gốc. Lệnh bật `--v1-observations --v1-publish --tccs-measurements`
và dùng Kafka ở `localhost:29092`. Thêm `--no-gui` để ẩn cửa sổ mô phỏng.
Để chạy riêng SUMO khi chưa có Kafka, dùng `./task sumo --demo`.

## 8. Chạy Spring Server

Chạy `./task spring` từ thư mục gốc. Lệnh dùng profile `local,analytics`, Projector
ở cổng 8094 và URL context nội bộ của Docker. Có thể chạy `./task spring --demo`
để dùng H2 mà không cần PostgreSQL.

Script tìm JDK 21 tại `server/.jdk-21` hoặc `/usr/lib/jvm/java-21-openjdk-*`,
sau đó dùng `JAVA_HOME` hoặc Java trên PATH.

Hoặc build JAR rồi chạy:

~~~bash
cd server
./mvnw -DskipTests package
export ORION_CONTEXT_URL="http://context-provider/datamodels.context-ngsi.jsonld"
java -jar target/server-0.0.1-SNAPSHOT.jar --spring.profiles.active=local,analytics --server.port=8085
~~~

Kiểm tra:

~~~bash
curl -fsS http://localhost:8085/api/system/health
~~~

Spring dùng PostgreSQL cho authentication/control và ClickHouse read-only cho Analytics; Analytics không làm realtime hoặc control phụ thuộc ClickHouse.

## 9. Chạy Dashboard

Chạy `./task fe` từ thư mục gốc hoặc `npm run dev` trong `frontend/`.

Mở http://localhost:5173, đăng nhập local:

~~~text
username: admin
password: admin123
~~~

Vite dùng cùng origin cho API và cookie phiên đăng nhập.

## 10. Xác nhận luồng từ SUMO tới Dashboard

### 10.1. Runtime health

~~~bash
urls=(
  "http://localhost:1026/version"
  "http://localhost:8123/ping"
  "http://localhost:8097/ready"
  "http://localhost:8098/ready"
  "http://localhost:8094/ready"
  "http://localhost:8095/ready"
  "http://localhost:8096/ready"
  "http://localhost:8085/api/system/health"
)
for url in "${urls[@]}"; do
  code=$(curl -s -o /dev/null -w "%{http_code}" "$url") \
    && echo "$url -> $code" \
    || echo "$url -> FAIL"
done
~~~

Projector ở trạng thái idle trước khi SUMO phát run là bình thường. Sau khi có RunStarted, /ready phải sẵn sàng, orion_apply_count tăng và lag giảm về 0.

### 10.2. Kiểm tra dữ liệu DE bằng ClickHouse

~~~bash
docker compose exec -T clickhouse clickhouse-client --query "SELECT count() FROM smart_traffic.kafka_raw_events"
docker compose exec -T clickhouse clickhouse-client --query "SELECT count() FROM smart_traffic.bronze_entity_events"
docker compose exec -T clickhouse clickhouse-client --query "SELECT count() FROM smart_traffic.silver_fact_traffic_observation"
docker compose exec -T clickhouse clickhouse-client --query "SELECT count() FROM smart_traffic.gold_fact_intersection_window"
~~~

Nếu Silver/Gold đang xử lý backlog, chờ vài phút rồi chạy lại; không reset checkpoint thủ công (cài `jq` bằng `sudo apt install -y jq` nếu chưa có):

~~~bash
curl -fsS http://localhost:8095/ready | jq .
curl -fsS http://localhost:8096/ready | jq .
~~~

### 10.3. Kiểm tra trên UI

* Realtime Overview/Intersections: số liệu đổi theo run mới, có simulation time và trạng thái Live.
* Intersection Detail: chọn A/B/C/D; signal và sensor lấy từ Orion current state.
* Analytics: window, comparison, trend, congestion, priority và signal operation đọc từ Gold qua Spring.
* GET /api/analytics/network/windows có thể trả 503 ANALYTICS_NOT_READY vì network mart hiện vẫn là scaffold WHERE 0; đây là gate của network mart, không phải lỗi realtime hay các mart intersection.

## 11. Chạy lại và dừng hệ thống

Normal restart không reset offset:

~~~bash
./task stack
~~~

Projector dùng group cố định và SQLite ledger; không tạo group mới, không dùng --reset-offsets --to-latest, không xóa ledger để né backlog. Khi cần dừng:

~~~bash
docker compose --profile v1-raw --profile v1-bronze --profile v1-silver --profile v1-gold stop
docker compose ps
~~~

`docker compose down` chỉ xóa container/network, không xóa named volume nếu không thêm -v.

## 12. Sự cố thường gặp

| Triệu chứng | Kiểm tra/xử lý |
|---|---|
| smart-traffic-kafka Waiting lâu | docker compose logs kafka --tail 100; Kafka có healthcheck 40 giây. Chờ tới healthy. |
| de-clickhouse dependency clickhouse failed | Đọc log ClickHouse; nếu thấy broken MergeTree parts như mục 6 thì chọn phục hồi hoặc reset demo có backup. |
| Raw/Bronze/Silver/Gold không tăng | Kiểm tra /ready từng service, Kafka topic và log processor; không tự đặt lại offset/checkpoint. |
| Frontend không có dữ liệu | Xác nhận Spring :8085, frontend :5173, frontend/.env.local có VITE_API_BASE_URL= rỗng và đã đăng nhập. |
| Dashboard báo Orion error 503 dù SUMO GUI vẫn chạy | SUMO GUI và Dashboard là hai luồng khác nhau. Dashboard đọc Orion qua Spring với JSON-LD context; trên Ubuntu cần export ORION_CONTEXT_URL=http://context-provider/datamodels.context-ngsi.jsonld trước khi khởi động Spring, rồi restart Spring. |
| release version 21 not supported | Đặt JAVA_HOME tới JDK 21 (export JAVA_HOME=/usr/lib/jvm/java-21-openjdk-amd64) rồi mở terminal mới. |
| SUMO không chạy | Kiểm tra SUMO_HOME, sumo --version, venv và Visualize/requirements.txt. |
| Permission denied khi ghi Visualize/artifacts | Container orion-projector mount ./Visualize/artifacts và có thể tạo thư mục thuộc root. Sửa: sudo chown -R $USER:$USER Visualize/artifacts rồi chạy lại traci_runner. |
| Docker build báo Permission denied trong de/artifacts | Dừng pytest/process đang giữ file, kiểm tra .dockerignore có loại de/artifacts/; không đưa runtime artifacts vào build context. |
| Analytics trả 503 | Phân biệt ANALYTICS_NOT_READY (mart chưa sẵn sàng/network scaffold) với ClickHouse unavailable; xem log Spring và /ready Gold. |
| Docker cần sudo | Thêm user vào group docker: sudo usermod -aG docker $USER rồi logout/login lại. |
| mvnw báo Permission denied | Cấp quyền thực thi: chmod +x server/mvnw. |
| Kafka Restarting liên tục (crash-loop) | Docker tự tạo data/kafka thuộc root nên Kafka (uid 1000) không ghi được. Sửa: sudo chown -R 1000:1000 data/kafka rồi docker compose up -d. |
| Daemon báo cannot stop container: permission denied | Profile AppArmor mồ côi sau khi nâng cấp Docker. Chạy sudo aa-remove-unknown rồi docker rm -f container kẹt. Lưu ý: aa-remove-unknown có thể gỡ nhầm profile của snap; nếu sau đó snap Docker không khởi động được (log báo missing profile snap.docker.dockerd) thì chạy sudo systemctl restart snapd.apparmor.service rồi khởi động lại Docker. |
| Container cùng mạng không kết nối được nhau (connect timeout) dù healthcheck pass | Kiểm tra có nhiều bản Docker chạy song song không: ps aux \| grep dockerd. Nếu thấy cả dockerd của snap lẫn /usr/bin/dockerd (docker-ce), hai daemon sẽ ghi đè iptables của nhau làm đứt mạng bridge. Tắt bản không dùng (ví dụ sudo systemctl disable --now docker.service docker.socket nếu container nằm trên snap) rồi restart daemon còn lại. Về lâu dài chỉ nên giữ một bản Docker. |

## 13. Lệnh thường dùng

Chạy `./task --help` để xem các lệnh. Khi các container realtime đã chạy,
có thể mở ba terminal riêng cho `./task spring --demo`, `./task sumo` và `./task fe`.
