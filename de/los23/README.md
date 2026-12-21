# LOS cho 23 làn tại 5 nút

Chạy riêng trên bản sao của mạng và nhu cầu trong Visualize/Visualize. Chương trình gọi SUMO dòng lệnh, không kết nối TraCI đang chạy, Kafka, ClickHouse, Projector, Spring, AI hay frontend. Không tự động chạy cùng task sumo. Kết quả dùng để chẩn đoán, chưa công bố lên Gold đang vận hành.

## Chạy từ PowerShell

### Thử nghiệm Phase 3–5 với ngân sách 4.800 xe/giờ

Chọn `mixed` để giữ các hướng rẽ trong thử nghiệm hỗn hợp hoặc `linked` để kiểm chứng nhánh được bảo vệ trên các tuyến liên nút. Hai bài thử có cùng tổng mục tiêu và cùng seed, có phân bố khác nhau. Chỉ so sánh phạm vi phương pháp, không xếp hạng hiệu quả giao thông bằng cách so trực tiếp điểm hai bài này.

```powershell
Set-Location D:\DO_AN_TTTN_v1\Smart_Data_Models
$profile = "mixed"
$out = Join-Path (Resolve-Path ..) ("LOS23-" + $profile + "-" + (Get-Date -Format yyyyMMdd-HHmmss))
Visualize\.venv\Scripts\python.exe -B -m de.los23 --profile $profile --cycles 7 --out $out
if ($LASTEXITCODE -eq 0) { Visualize\.venv\Scripts\python.exe -B -m de.los23.routes $out }
```

Các profile chỉ có hiệu lực khi gọi CLI độc lập. Dùng cùng ScenarioDemandActuator với bộ tham số riêng trong tiến trình thử, gọi tick mỗi 0,01 s, giữ logic chọn loại xe, lựa chọn làn xuất phát, xử lý chờ và tìm đường. Chỉ chạy FIXED tĩnh, không gọi các bộ điều khiển sự cố và AI. Tệp demand-profile.json ghi nguồn, đích và mục tiêu. Tổng mục tiêu gồm cả phần nền, loại bỏ các flow tương ứng bằng runtime_route_files để tránh sinh trùng. Mục tiêu theo giờ không bảo đảm đúng số xe vào mạng trong từng kỳ ngắn.

| Profile | Cách phân bổ |
|---|---|
| mixed | Chuyển 120 xe/h từ c_main sang 35113721#0 phía Bắc C, tiếp tục qua M và B. Tách 120 xe/h trong a_west_local đi qua A, M, D và 120 xe/h trong b_south_west đi qua B, M, C. Các phần còn lại giữ phân bố ban đầu. |
| linked | Chỉ đi thẳng tại A, B, C, D, M. Dùng 10 vị trí xuất phát. Chia 900 xe/h của c_main cũ thành 120 từ Bắc C, 420 qua C/East và 360 qua D, B, A. Từ B/East, b_main đi tới 1222962347#0, còn b_south_mid và c_main_branch đi về A qua nút phụ 411926607. |
| through | Bài đối chứng đi thẳng có cùng đích ở phía sau B. |
| corridors | Bài đối chứng có thêm vị trí biên 654858471#4 nhưng vẫn cùng đích sau B. |

Các mã có đuôi _branch dùng chung vị trí xuất phát với nguồn gốc. Nguồn mới là giả thiết của mô hình, chưa hiệu chuẩn bằng đếm xe thực địa. Không sử dụng kết quả chỉ đi thẳng để kết luận cho normal hoặc cho làn hỗn hợp có nhu cầu rẽ.

Với các bài thử mới, observed-demand.json tách số yêu cầu, số SUMO chấp nhận, xe đã xuất phát, xe đã đến đích, số lần lỗi định tuyến và mục tiêu. Lấy số xe còn chạy, đang chờ chèn, va chạm và teleport cuối kỳ từ dòng step cuối trong observed-summary.xml. Mỗi lượt xe đã chạy có thể qua nhiều vạch dừng. Không dùng tổng lượt qua vạch để đối chiếu ngân sách 4.800 xe/h.

### Cách xử lý hướng rẽ

- Phase 3 sử dụng đoạn thẳng trên Hình 38 trang 80 từ (8 m, 1,18) đến (20 m, 1), rồi hệ số 1 đến 34 m. Giữ kiểm tra độ đối xứng và sai lệch quỹ đạo. Không ngoại suy hoặc ép bán kính. Hệ số tính từ hình học mô phỏng là tham số mô hình.
- Phase 4 kiểm tra tín hiệu g và dòng ưu tiên G đối diện, dùng giao điểm tim tuyến rẽ với dòng thẳng để ước tính chiều dài chờ, chiều dài xe con trong tệp là đại diện 1 PCU. Hình 43 trang 86 được đọc gần đúng cho một làn đối diện, q0 từ 0 đến 700 và f từ 0,4 đến 0,5. Các giá trị Ppm dùng giả thiết quy đổi trục xe/h sang cùng cơ sở PCU. Không dùng khi nhiều làn đối diện hoặc thiếu dữ liệu. Không suy ra S từ P. F.12, F.14, F.17 là các giá trị tham khảo khi có hướng phải nhường. Không tự đặt thời gian xanh tương đương cho F.5.
- Khi chỉ có hướng được bảo vệ với cùng khoảng xanh, dùng F.3, F.11 và F.17 rồi F.5–F.6, Bảng 4. Kết quả mang tính nghiên cứu từ mô phỏng, không phải chứng nhận giao thông thực địa.

### Nhu cầu normal của ScenarioDemandActuator

Để dùng nguồn xe của dự án với FIXED và bộ đo demo, chạy từ thư mục dự án trong môi trường có SUMO và TraCI. Bảy chu kỳ 60 giây tương ứng 420 giây mô phỏng. Bước 0,01 giây tạo 42.000 bước TraCI, có thể mất nhiều phút. Để kiểm tra nhanh có thể dùng một chu kỳ.

```powershell
Set-Location D:\DO_AN_TTTN_v1\Smart_Data_Models
$out = Join-Path (Resolve-Path ..) ("LOS23-normal-" + (Get-Date -Format yyyyMMdd-HHmmss))
Visualize\.venv\Scripts\python.exe -B -m de.los23 --actuator --cycles 7 --out $out
if ($LASTEXITCODE -eq 0) { Visualize\.venv\Scripts\python.exe -B -m de.los23.routes $out }
```

Chế độ này dùng runtime_route_files để bỏ flow XML khỏi bản sao, NetworkRuntimeController.pre_step_actuators để sinh xe và configure_fixed_cycle để đặt chương trình riêng cho SUMO thử nghiệm. Kiểm tra từng mẫu trạng thái đèn với chương trình 60 giây. Không phát sự kiện, không có điều khiển từ giao diện hoặc kịch bản động. Không phải phép kiểm thử toàn bộ task sumo. Lệnh --compare chạy thêm một lần đối chứng cũng dùng actuator.

Tệp observed-demand.json lưu lượng yêu cầu, chấp nhận, vào mạng, còn chờ và lỗi. Lệnh de.los23.routes dùng một tiến trình SUMO riêng ở thời điểm 0 để thử các tổ hợp có trọng số dương, không chạy bước mô phỏng. Tệp candidate-routes.json ghi tuyến ban đầu. Tệp lane-coverage.csv đối chiếu cặp cạnh với tuyến xe thực tế gồm cả tuyến chưa hoàn thành. Các mã s, l, r, t lần lượt là đi thẳng, rẽ trái, rẽ phải, quay đầu. Cột served mới là số lượt qua vạch của làn. Cột pending là số xe còn trên làn vạch dừng có hướng được nhận diện. Khi có DISRUPTED_RUN, chỉ dùng số đếm để chẩn đoán. Cột engineering_blockers giữ riêng các hạn chế phương pháp. Sự vắng mặt của tuyến tại thời điểm 0 không chứng minh mọi kịch bản đều thiếu tuyến đó.

### Nhu cầu XML tĩnh

Cần SUMO trong PATH và môi trường Python của dự án. Chọn thư mục đầu ra mới cho mỗi lần chạy. Lệnh dừng nếu thư mục đã tồn tại.

```powershell
Set-Location D:\DO_AN_TTTN_v1\Smart_Data_Models
$out = Join-Path (Resolve-Path ..) ("LOS23-" + (Get-Date -Format yyyyMMdd-HHmmss))
Visualize\.venv\Scripts\python.exe -B -m de.los23 --out $out --cycles 2 --compare
if ($LASTEXITCODE -eq 0) { Start-Process (Join-Path $out index.html) }
```

Hai chu kỳ 90 giây từ mạng trống, bước 0,01 giây. Số chu kỳ không vượt quá thời gian cấu hình. Tùy chọn --compare chạy thêm một lần cùng đầu vào, so sánh tuyến, thời điểm rời từng cạnh, bản ghi xe và thống kê từng bước, trừ thời gian xử lý trên máy. Nếu khác, khóa LOS và trả mã lỗi. Không chứng minh sự tương đương của bộ điều khiển AI, dashboard trực tuyến hay chạy FIXED 60 giây.

- index.html là báo cáo tự chứa. Chọn mã làn để xem số xe qua vạch và còn chờ theo hướng.
- report.json lưu 23 dòng, kết quả theo nút, lý do thiếu, số đếm từng lớp xe, tham số, nguồn nhận diện đầu vào, phiên bản SUMO và chênh lệch so sánh. q, S, P có đơn vị PCU/h. delay_s có đơn vị giây/xe. S và P cấp hướng/làn có thể là giá trị trung gian khi chưa có LOS.
- observed.xml chứa cả tuyến xe chưa kết thúc. fcd.xml.gz và tls.xml.gz ghi từng bước. Thư mục còn chứa bản sao đầu vào và thống kê. Tệp quan sát tăng theo thời gian và số xe. Không dùng thư mục đầu ra làm đầu vào hệ thống đang chạy.

## Phạm vi phương pháp

Theo dõi từng lượt ghé của xe, lấy cạnh kế tiếp từ tuyến đã giải quyết và đối chiếu làn nội bộ đầu tiên khi vượt vạch. Tách trường hợp tạm đi trên làn chưa thể rẽ rồi chuyển làn. Kiểm tra xe vào + chuyển vào − chuyển ra = qua vạch + tồn cuối theo loại xe và hướng, với tồn đầu bằng 0. Không dùng riêng tỷ lệ xe đã ra. Mất mẫu, tín hiệu sai, mất xe hoặc mất cân bằng sẽ khóa kết quả liên quan. Chưa đo được nhu cầu bị giữ ngoài đoạn vạch dừng.

Tái sử dụng hồ sơ kỹ thuật và công thức Gold. Chỉ tính theo các hướng có nhu cầu ròng dương trong kỳ từ mạng trống, khi mọi hướng đó có dòng bão hòa hợp lệ và cùng khoảng xanh được bảo vệ. Đây là giả thiết nghiên cứu của dự án. Không coi một hướng bằng 0 trong kỳ là quyền xóa hướng khỏi mạng. Dùng F.3, F.17, F.5–F.6 và Bảng 4. Làn không có nhu cầu, bán kính chưa đủ căn cứ, quay đầu đang có nhu cầu hoặc cần F.3.2 không được gán điểm thay thế.

Đối chiếu request của SUMO theo vị trí làn nội bộ cuối trong intLanes. Danh sách ưu tiên cùng pha và lưu lượng ứng viên đối diện chỉ dùng để kiểm tra. Cần xác minh hướng đối diện, vùng chờ, đồ thị F.3.2, hệ số bán kính, dòng quay đầu và điều kiện áp dụng thời gian xanh trước khi mở thêm nhánh tính. Không áp dụng cho đèn thích nghi hoặc luồng có người đi bộ.

## Đối chiếu toàn giờ

Để quan sát đủ 3.600 giây theo XML gốc, dùng --cycles 40 trên một thư mục mới. Lần chạy độc lập này sử dụng các flow trong intersection.rou.xml. Lệnh task sumo chuyển quyền tạo xe sang ScenarioDemandActuator và có thể dùng chu kỳ khác. Không suy rộng số liệu giữa hai chế độ.

Hai chỉ số bổ sung hoàn toàn tách khỏi LOS mô hình và tổng hợp nút.

- research.mean_speed_deficit_s tích phân max(0, 1 − v / v_ref) theo thời gian trên các cạnh cảm biến. v_ref là giá trị nhỏ hơn giữa giới hạn làn và tốc độ tối đa của loại xe. Bỏ thời gian trên kết nối nội bộ, giữ liên tục lượt xe chuyển làn, gán về làn qua vạch. Lấy trung bình các lượt hoàn tất trong kỳ, gồm cả xe không dừng. Xe chưa qua vạch không thuộc mẫu này. reference_band so sánh giá trị với các mốc Bảng 4 chỉ để tham khảo. Không đồng nhất với timeLoss của SUMO hoặc thời gian trễ F.5. mean_stopped_s tính riêng với ngưỡng tốc độ dưới 0,1 m/s.
- signal.uniform_wait_s là kỳ vọng chờ đến xanh của lượt đến đều ngẫu nhiên, không hàng chờ và không cộng thời gian nhường. Với một khoảng ngoài xanh dài R trong chu kỳ C, xác suất đến ngoài xanh là R/C và thời gian còn lại trung bình R/2. Tích hai giá trị là R²/(2C). Chỉ xuất nếu các hướng có chung cửa sổ xanh và đã kiểm tra tín hiệu. Không chuyển thành điểm LOS hoặc bù làn trống.

## Kiểm thử

```powershell
Set-Location D:\DO_AN_TTTN_v1\Smart_Data_Models
Visualize\.venv\Scripts\python.exe -B -m unittest de.tests.gold_runtime.test_los23 de.tests.gold_runtime.test_tccs_delay
```

Bộ đo độc lập không sửa schema, đường dẫn xuất bản hay công thức cũ. Để ngừng sử dụng chỉ cần ngừng gọi lệnh trên.

## Đối chiếu độ nhạy với bán kính 8 m

Mặc định `--radius-mode STRICT_TCCS` giữ nguyên miền Hình 38 từ 8 đến 34 m.
Chọn `ESTIMATED_TCCS` để xuất thêm kết quả ước tính cho cùng một lần đo.
Ví dụ chạy normal, FIXED với ScenarioDemandActuator và bảy chu kỳ 60 giây.

```powershell
Set-Location D:\DO_AN_TTTN_v1\Smart_Data_Models
$out = Join-Path (Resolve-Path ..) ("LOS23-normal-estimated-" + (Get-Date -Format yyyyMMdd-HHmmss))
Visualize\.venv\Scripts\python.exe -B -m de.los23 --actuator --cycles 7 --radius-mode ESTIMATED_TCCS --out $out
if ($LASTEXITCODE -eq 0) { Start-Process (Join-Path $out "index.html") }
```

Chỉ khi tính báo cáo, với hướng rẽ trái hoặc phải có bán kính tiếp tuyến dương dưới 8 m,
kiểm tra lại độ đối xứng và độ khớp quỹ đạo rồi mới dùng 8 m để tra hệ số 1,18.
Giữ nguyên bán kính trên 34 m ngoài miền áp dụng. Không áp dụng cho quay đầu,
thiếu hình học, thiếu nhu cầu hoặc các lỗi đo. Bán kính suy từ tim làn SUMO chưa được đo ngoài thực địa.
Giả định biên dưới phục vụ phân tích độ nhạy, không phải quy tắc của TCCS.

- `index.html` và `report.json` chứa kết quả theo chế độ đã chọn.
- Khi bật ước tính, `strict.html` và `strict.json` chứa kết quả nghiêm ngặt từ cùng số đếm, pha đèn và kiểm tra chất lượng.
- `radius_m` lưu giá trị hình học và `lookup_radius_m` lưu giá trị tra biểu đồ. Hướng áp dụng có `f_r_method=ESTIMATED_FLOOR_8M`.
- Dấu * và `uses_radius_floor` đánh dấu làn có nhu cầu dương sử dụng giả định, kể cả khi lý do khác vẫn chặn LOS.

## Thử nghiệm hỗn hợp mở rộng theo ba giai đoạn

```powershell
Set-Location D:\DO_AN_TTTN_v1\Smart_Data_Models
$out = Join-Path (Resolve-Path ..) ("LOS23-mixed-" + (Get-Date -Format yyyyMMdd-HHmmss))
Visualize\.venv\Scripts\python.exe -B -m de.los23 --profile mixed --cycles 7 --radius-mode EXTENDED_STUDY --out $out
if ($LASTEXITCODE -eq 0) { Invoke-Item (Join-Path $out "index.html") }
```

Thêm `--gui` nếu cần xem SUMO trực tiếp. Mặc định của chương trình vẫn là STRICT_TCCS.
Bốn báo cáo dùng chung một lần quan sát SUMO, cùng số đếm, pha và kiểm tra chất lượng.
Các tệp JSON tương ứng là strict, floor, fit và report. Chỉ có nhánh thử nghiệm cuối dùng G.14 cho xanh phải nhường.

1. `mixed` dùng bản sao cấu hình normal, chuyển 120 xe/h từ c_main sang c_north,
   tách 120 xe/h mỗi nguồn a_west_local và b_south_west sang các tuyến đi thẳng liên nút.
   Kiểm tra tổng mục tiêu 4.800 xe/h trong demand-profile.json. Số xe thực vào mạng có thể dao động.
   strict.html giữ kiểm tra gốc, floor.html cho phép ngưỡng 8 m với hình học đạt điều kiện.
2. fit.html thử khớp đường tròn Kasa cho hướng rẽ trái có bán kính tiếp tuyến dưới 8 m và bị loại
   ở bước kiểm tra hình học. Yêu cầu ít nhất 5 điểm khác nhau trên tim làn nội bộ SUMO,
   đổi hướng liên tục về trái, sai số bán kính lớn nhất ở các điểm mẫu ≤ 0,60 m và 0 < R ≤ 34 m.
   Lưu sai số RMS, sai số lớn nhất, bán kính tiếp tuyến, bán kính khớp và bán kính tra.
   Hình 38 trang 80 chỉ có miền 8–34 m. Dùng max(8, R) là giả định nghiên cứu.
   Tim làn trong bản đồ không phải quỹ đạo đo thực địa. Ngưỡng và cách khớp đều do dự án chọn.
3. index.html thử cách tính trễ trong G.14 trang 118–119 khi các hướng có cùng cửa sổ xanh.
   Dòng rẽ trái phải nhường cần đối diện một làn được xác minh, điểm xung đột, q0 và P hợp lệ.
   F-12 đến F-14 trang 85–87 dùng Ppt = 0 cho rẽ trái chỉ có xanh phải nhường.
   Hình 43 được nội suy gần đúng trong q0 từ 0 đến 700 và f từ 0,4 đến 0,5.
   Dùng PCU/h theo định nghĩa q0 trang 85 dù trục biểu đồ ghi xe/h. Dùng chiều dài xe car của SUMO
   và giao điểm tim làn để ước tính số xe chờ trong nút. Cần hiệu chuẩn trước khi dùng cho thiết kế.
   F-3 trang 81 và F-17 trang 89 tổng hợp S và P riêng theo tỷ trọng nhu cầu.
   F-21 đến F-23 và F-36 trang 98–100 dùng f = (xanh + 1)/chu kỳ và g = q/(f S).
   Kiểm tra ví dụ G.14 làn Tây 2, dòng 2 và 3, chu kỳ 75 s, xanh hiệu dụng 37 s, q = 574,
   S = 1887 PCU/h, cho 14 s/xe khi làm tròn và LOS A. Bảng 4 áp dụng cho xe cơ giới.

Dấu * chỉ làn dùng giả định mở rộng. Không công bố tự động kết quả lên Gold, API hoặc dashboard.
Không suy rộng độ bao phủ giữa các seed, khoảng đo hoặc điều khiển thích nghi.

## Gold và dashboard chính

Chạy từ thư mục chứa Taskfile trên Windows với ClickHouse đã áp dụng migration 012.
Tài khoản gold_analytics_writer cần SELECT và INSERT trên smart_traffic.gold_los23_studies_v1.
Tài khoản gold_dashboard_reader cần SELECT trên cùng bảng. Migration nằm trong nhóm
v1-gold, được cấp quyền theo quy tắc gold_ của provision_gold_accounts.
Spring cần profile analytics và bản biên dịch có LosStudyController.

```powershell
Set-Location D:\DO_AN_TTTN_v1\Smart_Data_Models
task los23
```

Tác vụ chạy thử nghiệm riêng 7 chu kỳ rồi gọi de.gold.los23 qua `--publish`.
Lượt chạy độc lập chỉ phục vụ đối chứng. Dashboard chọn theo simulation_run_id của lượt chung.
GET /api/analytics/los23?runId=<mã-lượt> lấy bản công bố mới nhất của lượt này.
Khi cần thử lại công bố từ thư mục đã hoàn tất, dùng
`Visualize\.venv\Scripts\python.exe -B -m de.gold.los23 <thư-mục-kết-quả>`.
Giữ nguyên tên thư mục và dữ liệu sẽ giữ nguyên mã bản ghi.

Python sử dụng HTTP ClickHouse cục bộ, mặc định 127.0.0.1 cổng 8123,
cấu hình qua CLICKHOUSE_HOST, CLICKHOUSE_PORT, GOLD_ANALYTICS_WRITER_USER và
GOLD_ANALYTICS_WRITER_PASSWORD. Mỗi bản ghi gói trọn các phương pháp cùng kỳ đo.
Trình công bố từ chối các kỳ thiếu dữ liệu đo, sai ngân sách, lệch số đếm hoặc pha đèn
giữa các báo cáo. Làn chưa có LOS vẫn giữ lý do. Đây là nhánh Gold nghiên cứu riêng
từ tệp quan sát SUMO, không sử dụng Kafka, Raw, Bronze, Silver hoặc công bố OFFICIAL.
## Chạy tích hợp trên Windows

`task sumo` khởi động một tiến trình SUMO FIXED với phân bố mixed và tổng mục tiêu
4.800 xe/h. V1 tiếp tục xuất quan sát qua Kafka. Cùng tiến trình ghi FCD, TLS, tuyến xe
và tóm tắt theo bước vào thư mục los23 dưới mã lượt dùng chung của Docker.
Cứ đủ 60 giây mô phỏng, bộ thu ghi nguyên tử minute-<giây>.json trong thư mục
los23 của lượt. Gold đọc các mốc này từ thư mục chia sẻ, tính từng phút, 5 phút trượt
và lũy kế rồi cập nhật một bản ghi progressive trong gold_los23_studies_v1.
Sau khi đổi mã cần build lại de-gold-runtime và khởi động lại Spring, sau đó chạy
một lượt mới. Các lượt cũ không có mốc đo sẽ không tự sinh kết quả từng phút.
Không chạy thêm `task los23`. Khi lượt FIXED không đổi kịch bản kết thúc đủ chu kỳ,
launcher còn tính báo cáo đối chứng cuối lượt. API ưu tiên báo cáo này nếu cùng mốc.

Chọn lượt tại /analytics?run=<mã-lượt>. Heatmap tính từng phút và khoảng trượt
5 phút từ các lần xe vào, ra, chuyển làn và hàng chờ hai đầu kỳ. Toàn lượt bao gồm
khởi động. Mức theo hướng là mức xấu nhất khi tất cả làn đủ điều kiện.
Trong Intersection Details chọn đường để xem từng làn của lượt hiện tại.
Nếu Raw dùng schema chưa hỗ trợ approach_time_loss_sec, launcher bỏ trường tùy chọn này
trước khi tạo bản ghi V1. Không tự động sửa hay xóa các bản ghi đã cách ly.
Gold mặc định kiểm tra mỗi 10 giây thực. FE kiểm tra mỗi 3 giây khi đã có kết quả
lũy kế. Gold thử lại nếu ClickHouse gián đoạn và đọc lại mốc khi khởi động lại.
Dùng `task sumo-normal` để giữ cấu hình cũ, `task sumo-ai` cho ADAPTIVE.
Thay đổi nhu cầu ở từng nút vẫn giữ các phút đã đo. Điều kiện hiển thị theo từng nút.
Độ trễ dùng năng lực tham chiếu chưa hiệu chỉnh cho mưa, thi công hay sự cố.
Khoảng điều khiển khác FIXED hoặc có tín hiệu lệch pha không được xếp mức tương ứng.
Dừng giữa phút sẽ giữ các phút đã đóng.
## LOS vận hành trên Analytics

Giữ nguyên LOS23 gốc. Với làn thiếu mẫu nhưng có xe, Gold thử tính lại từ
các bộ đếm gốc trong 120, 180 rồi 300 giây liên tiếp cùng điều kiện tại nút.
Nếu vẫn thiếu kết quả, Gold có thể ước tính từ phần tăng timeLoss trên làn
trong kỳ, chia cho số xe có mẫu hợp lệ, kể cả xe chưa qua vạch. Đây là chỉ báo
vận hành. Thời gian ngoài khoảng đo và trước khi xe vào làn không được cộng.
Làn không có nhu cầu chỉ hiện thông thoáng khi xác nhận trống liên tục,
không có gián đoạn hay sự cố đóng làn. Trạng thái này không được tính như A.

Heatmap, KPI, xếp hạng và chi tiết dùng cùng khoảng được chọn. Mức hướng là
mức của làn có độ trễ lớn nhất trong các làn xếp được. Viền đứt chỉ ước tính
hoặc kết quả một phần. Thời gian E/F dùng các phút không chồng lấn.
Cần lượt chạy mới để thu bằng chứng làn trống và tổn thất từng xe.
