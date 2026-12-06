# Tổng quan phương pháp huấn luyện Multi-Agent DQN

Tài liệu mô tả implementation hiện tại của `AI_Control_Traffic_Light` và notebook `AI_Control_Traffic_Light_Colab.ipynb`. Các giá trị mặc định lấy từ `config/rl_parameters.yaml`; notebook có thể ghi đè một số giá trị khi chạy.

## 1. Mục tiêu và cách tiếp cận

Hệ thống học cách điều khiển đèn giao thông bằng cách tương tác trực tiếp với mô phỏng SUMO. Agent quan sát giao thông, chọn hành động điều khiển đèn, chờ mô phỏng tiến lên rồi nhận reward từ trạng thái mới. Qua nhiều lần tương tác, agent điều chỉnh mạng neural để ưu tiên các hành động có lợi về dài hạn.

Mục tiêu được thể hiện qua reward: giảm hàng chờ, giảm số xe đang chờ/dừng, tăng số xe hoàn thành hành trình và hạn chế ùn tắc lan ngược từ phía hạ lưu (spillback). Đây là học tăng cường, không có nhãn “hành động đúng” được chuẩn bị sẵn và không train từ CSV lịch sử.

Mỗi giao lộ có một DQN riêng, gồm mạng online, mạng target và replay buffer riêng. Các agent không dùng chung trọng số. Chế độ cooperative bổ sung thông tin láng giềng và trộn reward cục bộ với reward toàn mạng. `AgentManager` điều phối tất cả agent trong cùng một tiến trình; hiện chưa có centralized critic hoặc mạng trộn giá trị như QMIX.

## 2. Môi trường và các agent

Tất cả agent cùng tác động lên một mô phỏng SUMO. Không khởi chạy một SUMO riêng cho từng agent: hành động ở một giao lộ có thể ảnh hưởng đến giao lộ khác qua dòng xe di chuyển trong mạng.

| Agent | Tên hiển thị | Agent láng giềng theo cấu hình hiện tại |
|---|---|---|
| A | Node1 | B, M |
| B | Node6 | A |
| C | Node7 | M, D |
| D | Node4 | C |
| M | Node3 | A, C |

Node2 và Node5 không phải node có bộ điều khiển đèn TLS trong catalog SUMO hiện tại, nên không được tạo agent điều khiển đèn tại đó. Alias được chuẩn hóa và danh sách agent được kiểm tra với catalog trước khi train.

Các nguồn dữ liệu chính, tính từ repo root:

| Nguồn | Vai trò |
|---|---|
| `Visualize/Visualize/intersection.sumocfg` | Cấu hình chạy SUMO |
| `Visualize/Visualize/intersection.net.xml` | Mạng đường, làn và đèn tín hiệu |
| `Visualize/Visualize/intersection.rou.xml` | Các định nghĩa xe và tuyến trong mô phỏng |
| `Visualize/Visualize/detectors.add.xml` | Cấu hình detector |
| `Visualize/generated/network_topology_catalog.json` | Ánh xạ node, TLS, hướng tiếp cận và làn đường |
| `Visualize/configuration/model_parameters.yaml` | Tham số mô hình SUMO, detector và nhu cầu giao thông |
| `AI_Control_Traffic_Light/config/rl_parameters.yaml` | Siêu tham số DQN và reward |

Backend còn áp dụng demand profile/scenario khi khởi tạo episode. Vì vậy, lưu lượng thực tế phụ thuộc cả SUMO assets lẫn logic runtime và scenario được chọn.

## 3. Trạng thái đầu vào của mỗi agent

### Quan sát cục bộ

Mỗi agent nhận snapshot mới từ `SumoBackend.get_snapshot_fresh(node_id)` qua TraCI. Snapshot được chuyển thành vector cục bộ 17 phần tử:

| Thành phần | Số phần tử | Ý nghĩa |
|---|---:|---|
| Queue, waiting, occupancy cho North/South/East/West | 12 | Mỗi hướng có 3 đặc trưng giao thông |
| Pha hiện tại dạng one-hot | 4 | NS_GREEN, NS_YELLOW, EW_GREEN, EW_YELLOW |
| Tỷ lệ thời gian pha còn lại | 1 | `phase_remaining / green_duration`, giới hạn trong [0, 1] |

Queue dùng `queue_length_vehicles`, waiting dùng `waiting_vehicle_count`, occupancy dùng `occupancy_pct`. Hướng không tồn tại tại một giao lộ được điền 0 để giữ nguyên kích thước đầu vào; ví dụ A, B và D hiện chỉ có ba hướng tiếp cận trong catalog.

Queue được chia cho `max_queue_veh=50`, waiting được chia cho `max_waiting=30`, sau đó giới hạn trong [0, 1]. Occupancy được đưa về thang [0, 1] theo hàm chuẩn hóa hiện tại. Các ngưỡng này là giá trị cấu hình, không tự học từ dữ liệu.

`waiting_vehicle_count` là **số xe đang chờ**, không phải tổng thời gian chờ tính bằng giây. Cần giữ đúng ý nghĩa này khi trình bày reward và kết quả.

### Thông tin từ láng giềng

Trong chế độ cooperative, mỗi agent gửi thông điệp qua `CommunicationBus` trong bộ nhớ. Thông điệp chứa hàng chờ theo hướng, tổng số xe chờ, occupancy trung bình, pha đèn, thời gian còn lại, dung lượng hạ lưu, áp lực spillback và hành động đã áp dụng ở chu kỳ trước. Mặc dù trường có tên `intended_action`, giá trị hiện được lấy từ `_prev_actions`, không phải hành động mới sắp chọn.

Agent nhận tối đa hai khối thông tin láng giềng. Thiếu láng giềng hoặc thông điệp thì khối tương ứng được điền 0. Với cấu hình hiện tại:

```text
observation_dim = 17 local + 2 × 12 neighbor = 41
```

Trong chế độ independent, 24 phần tử dành cho láng giềng được điền 0; kích thước đầu vào vẫn là 41.

Một giới hạn cần biết: `neighbor_block()` hiện tạo 13 giá trị rồi cắt xuống `neighbor_block_dim=12`, làm mất phần tử cuối của one-hot hành động láng giềng. Thời gian pha còn lại có trong thông điệp nhưng chưa được đưa vào khối vector này. Do đó, không nên mô tả rằng mạng hiện sử dụng đầy đủ mọi trường trong thông điệp. Nếu chỉnh kích thước vector, cần đồng bộ cấu hình và train lại model tương ứng.

## 4. Không gian hành động

Mỗi agent ước lượng Q-value cho bốn hành động rời rạc:

| Mã | Hành động | Ý nghĩa theo API điều khiển |
|---|---|---|
| 0 | KEEP_CURRENT_PHASE | Giữ pha hiện tại |
| 1 | SWITCH_TO_NEXT_PHASE | Yêu cầu chuyển sang pha kế tiếp |
| 2 | EXTEND_GREEN_5S | Yêu cầu tăng thời gian xanh dựa trên thời gian còn lại thêm 5 giây |
| 3 | EXTEND_GREEN_10S | Yêu cầu tăng thời gian xanh dựa trên thời gian còn lại thêm 10 giây |

Hành động được thực thi qua `ActionExecutor` và `SumoSignalController`, bao gồm xử lý pha vàng và trạng thái chuyển pha. Gia hạn xanh chỉ hợp lệ khi đang ở pha xanh và không có yêu cầu chuyển pha chờ xử lý. Nếu agent chọn hành động không hợp lệ, executor đổi thành KEEP; replay buffer lưu mã hành động thực tế đã áp dụng.

Khi train, các signal controller được chuyển sang manual mode để agent điều khiển và tắt emergency preemption. Cách triển khai thời gian giữ pha vẫn phụ thuộc controller; bốn action trên là giao diện điều khiển, không phải bốn chương trình đèn độc lập.

## 5. Thiết kế reward

Ký hiệu tại một lần quan sát:

- `q_i`: tổng số xe trong hàng chờ của các hướng tại giao lộ i.
- `w_i`: tổng số xe đang chờ tại giao lộ i.
- `h_i`: tổng `full_link_halting_count` tại giao lộ i.
- `ΔT`: số xe hoàn thành hành trình trong toàn mạng kể từ lần ra quyết định trước.
- `N`: số agent đang điều khiển.

### Reward cục bộ

Với các hệ số mặc định:

```text
r_local_i = -0.10 × q_i
            -0.15 × w_i
            -0.05 × h_i
            +0.20 × (ΔT / N)
```

Phần throughput cục bộ hiện là throughput toàn mạng chia đều cho các agent, không đo riêng số xe đi qua từng giao lộ. `ΔT` được tính từ chênh lệch bộ đếm xe thoát mạng tích lũy của backend, bao gồm tất cả micro-step giữa hai lần quyết định.

### Reward toàn mạng

```text
r_global = -0.05 × Σq_i
           -0.08 × Σw_i
           +0.15 × ΔT
           -P_spillback
```

`P_spillback` được cộng trên các corridor khai báo trong `DOWNSTREAM_CORRIDORS`. Với mỗi corridor, nếu occupancy hạ lưu chuẩn hóa lớn hơn 0.7 thì cộng `occupancy²`; nếu snapshot giao lộ hạ lưu có `spillback_detected=True` thì cộng thêm 5. Cấu hình hiện chỉ khai báo corridor A → M và M → C, nên thành phần phạt này chưa bao phủ mọi liên kết trong mạng.

### Reward dùng để cập nhật DQN

```text
cooperative: r_i = 0.5 × r_local_i + 0.5 × r_global
independent: r_i = r_local_i
```

Reward chung khuyến khích agent cân nhắc tác động lên toàn mạng: giảm hàng chờ tại một nút nhưng đẩy xe vào nút hạ lưu đang đầy có thể dẫn đến reward xấu hơn. Tuy nhiên, hiệu quả này cần được kiểm chứng bằng thực nghiệm; công thức reward không bảo đảm tự động tìm được phương án tối ưu.

## 6. Cách DQN học từ trải nghiệm

Mỗi agent dùng mạng MLP với cấu trúc mặc định:

```text
41 đầu vào → Dense 128/ReLU → Dense 64/ReLU → Dense 32/ReLU → 4 Q-value tuyến tính
```

Mạng online chọn hành động và được cập nhật bằng backpropagation với Adam, learning rate 0.001. Implementation hiện dùng NumPy trên CPU. Mạng target có cùng cấu trúc, khởi tạo bằng trọng số online và chỉ được đồng bộ theo lịch của vòng train.

Trong lúc train, agent chọn hành động theo epsilon-greedy: xác suất epsilon chọn ngẫu nhiên, còn lại chọn hành động có Q-value lớn nhất. Mặc định epsilon bắt đầu ở 1.0, nhân 0.995 sau mỗi episode và không giảm dưới 0.05. Với notebook chỉ chạy 5 episode, epsilon còn khoảng 0.975; đây chủ yếu là giai đoạn chạy thử và khám phá.

Mỗi trải nghiệm được lưu dưới dạng:

```text
(observation_t, applied_action_t, reward_t+1, observation_t+1, done)
```

Replay buffer chứa tối đa 50.000 transition **cho mỗi agent**. Khi có ít nhất 64 transition, agent lấy ngẫu nhiên minibatch 64 mẫu để cập nhật mạng; thông thường mỗi agent thực hiện một lần replay tại mỗi chu kỳ quyết định sau khi đủ mẫu.

Target cho từng mẫu được tính theo DQN tiêu chuẩn:

```text
y = reward + (1 - done) × gamma × max_a Q_target(next_observation, a)
gamma = 0.95
loss = mean(0.5 × (Q_online(observation, applied_action) - y)²)
```

Khi `done=True`, target chỉ còn reward và không cộng Q-value tương lai. Thuật toán hiện không phải Double DQN và không dùng prioritized experience replay.

Mạng target được sao chép từ online sau mỗi 10 episode, theo trainer/notebook. Vì notebook mặc định chỉ chạy 5 episode, chưa có lần đồng bộ target theo lịch sau khởi tạo trong lượt chạy ngắn đó.

## 7. Một episode diễn ra như thế nào?

Episode là một lượt chạy mô phỏng từ đầu đến mốc thời gian kết thúc đã cấu hình. Trình tự chính:

1. Dừng kết nối SUMO của episode trước, tạo backend mới và khởi động mô phỏng.
2. Áp dụng scenario/demand profile, đưa signal controller vào chế độ agent điều khiển.
3. Xóa thông điệp, bộ đếm reward và trạng thái transition đang chờ của episode trước.
4. Thu snapshot cùng chu kỳ cho các node; tính reward từ kết quả của hành động trước đó.
5. Gửi/nhận thông điệp láng giềng và xây observation mới.
6. Nếu có observation trước đó, lưu transition và cập nhật online network bằng replay khi đủ mẫu.
7. Chọn hành động mới cho các agent từ bộ observation đã thu, rồi áp dụng lần lượt qua controller.
8. Cho SUMO tiến thêm một khoảng ra quyết định, rồi lặp lại từ bước 4.
9. Tại cuối episode, thu observation/reward cuối, lưu transition với `done=True` và không phát hành động mới.
10. Trainer đồng bộ target nếu đến lịch, giảm epsilon, ghi metrics và lưu checkpoint theo chính sách của trainer.

Ở lần quan sát đầu tiên chưa có hành động trước đó, nên chưa tạo transition học. Các agent được điều phối đồng bộ về mốc quan sát, nhưng việc tính toán và gọi controller chạy tuần tự trong cùng tiến trình Python.

Qua các episode trong cùng một phiên train, online/target network, replay buffer và trạng thái Adam được giữ lại; SUMO và trạng thái ngắn hạn được reset. Như vậy, mô phỏng bắt đầu lại nhưng agent tiếp tục học từ kinh nghiệm đã có.

## 8. Phân biệt bước SUMO, bước quyết định và episode

| Đại lượng | Mặc định/giá trị notebook | Ý nghĩa |
|---|---|---|
| `SUMO_STEP_LENGTH` | 0.01 giây | Một bước tiến của mô phỏng vật lý |
| `decision_interval_sec` | 5 giây | Khoảng giữa hai lần agent ra quyết định |
| `EPISODE_SECONDS` | 120 giây trong notebook | Mốc kết thúc một episode, tính bằng thời gian mô phỏng |
| `NUM_EPISODES` | 5 trong notebook | Số lượt reset và train; YAML mặc định 500 |

Với cấu hình notebook, một khoảng quyết định chứa 500 bước SUMO. Một episode 120 giây có khoảng 24 lần ra quyết định và 24 transition cho mỗi agent; có thêm lần quan sát kết thúc để hoàn thiện transition cuối.

Không nhầm `metrics.steps` với số lần ra quyết định: collector hiện đếm số lần ghi snapshot, bao gồm quan sát ban đầu và cuối episode. Với episode chia hết cho khoảng quyết định, số này thường lớn hơn số transition một đơn vị.

`EPISODE_SECONDS` không phải thời gian thực chờ trên Colab. Thời gian chạy phụ thuộc số bước mô phỏng, số xe, chi phí thu snapshot và cập nhật DQN. Notebook truyền tham số này vào `TrafficEnvironment(max_sim_time_sec=...)`; CLI defaults to 420 simulated seconds with 120 seconds of warm-up, matching the current backend limit. Override with `--episode-seconds` and `--warmup-seconds`, keeping the episode within `SIM_END_SEC`.

## 9. Quy trình trong notebook Colab

Notebook thực hiện lần lượt: cài SUMO/TraCI và dependency; nạp source bundle hoặc Git revision đã có các bản sửa; thiết lập đường dẫn và chạy headless; kiểm tra SUMO assets/catalog; chạy smoke test 15 giây; sau đó train chính thức với cấu hình người dùng chọn.

Smoke test dùng SUMO thật, giảm batch size để xác nhận replay có cập nhật trọng số, kiểm tra transition cuối và thử save/load. Smoke test không đo chất lượng điều khiển hay chứng minh model đã hội tụ.

Notebook train mặc định 5 episode × 120 giây, scenario `normal`, mode `cooperative`, đồng thời tắt live stream và các cờ publish ngoài. Train này không cần một Kafka/Orion stack đang chạy. Mỗi lần chạy tạo thư mục experiment riêng, sao chép checkpoint và metadata SUMO sau từng episode. Có thể bật `USE_DRIVE` hoặc tải ZIP kết quả trước khi runtime tạm kết thúc.

Tăng thời lượng episode giúp quan sát được diễn biến xe đến giao lộ, tích hàng chờ và thoát mạng. Tăng số episode giúp thu thêm kinh nghiệm và giảm epsilon. Chỉ tăng một trong hai không bảo đảm thay thế được vai trò của đại lượng còn lại.

## 10. Đầu ra và cách đọc kết quả

| Đầu ra | Nội dung |
|---|---|
| `agent_<node>.npz` | Trọng số mạng online NumPy |
| `agent_<node>.meta.json` | Agent ID, epsilon và một số thông số cấu trúc mạng |
| `agent_<node>.keras` | Marker tương thích; không phải model Keras thực |
| `episode_*.json`, `history.json` | Reward và các metric theo episode |
| `experiment.json` | Cấu hình experiment trong notebook |
| `sumo-runs/` | Manifest/catalog được sao chép từ backend cho các lượt chạy |

Checkpoint hiện không lưu replay buffer, moment Adam, trạng thái target network riêng hay bộ sinh số ngẫu nhiên. Khi load, target được sao chép từ online. Vì vậy, warm start nạp policy và epsilon để học tiếp, nhưng không khôi phục chính xác toàn bộ phiên train bị gián đoạn. Cần dùng cấu hình kích thước state/action và kiến trúc tương thích với checkpoint.

Các metric cần đọc đúng nghĩa:

- `global_reward`: tổng reward toàn mạng qua các lần ghi nhận; không phải tổng reward kết hợp mà từng agent dùng để học.
- `avg_queue`: trung bình số xe hàng chờ trên các mẫu hướng được thu.
- `avg_waiting`: trung bình số xe đang chờ trên các mẫu hướng, không phải thời gian chờ trung bình.
- `throughput`: tổng số xe hoàn thành hành trình trong episode.
- `spillback_events`: số lần snapshot node có cờ spillback, không nhất thiết là số sự kiện ùn tắc độc lập.

## 11. Cách đánh giá phương pháp

Ba chế độ hỗ trợ đối chiếu:

| Chế độ | Cách điều khiển/học |
|---|---|
| `fixed` | Chương trình đèn SUMO mặc định; không cập nhật DQN |
| `independent` | DQN từng node với observation cục bộ và reward cục bộ |
| `cooperative` | DQN từng node có thông điệp láng giềng và reward local/global kết hợp |

Để so sánh policy đã train, cần nạp đúng checkpoint của từng chế độ, dùng hành động greedy (`train=False`), thống nhất scenario, thời lượng, nhu cầu giao thông và SUMO seed giữa các phương án; lặp lại trên nhiều seed để đo độ biến động. Chỉ đặt seed Python/NumPy không thay thế việc cấu hình `SUMO_SEED` trước khi import backend.

Script `training/evaluate.py` hiện tạo môi trường rồi chạy `train=False` nhưng chưa gọi `load_models()`. Nếu chạy nguyên trạng, kết quả của hai chế độ DQN là từ mạng mới khởi tạo, không phải policy đã train. Đây là giới hạn hiện tại cần xử lý khi thực hiện thực nghiệm so sánh.

Nên đánh giá trên kịch bản/seed khác dữ liệu train, cùng thời lượng episode, vì reward tổng phụ thuộc cả độ dài lượt chạy. Reward tăng trong vài episode hoặc trọng số thay đổi chỉ chứng minh quá trình học đang hoạt động; cần các metric giao thông và baseline để kết luận hiệu quả.

## 12. Các file triển khai để tham chiếu

Các đường dẫn dưới đây tính từ thư mục `AI_Control_Traffic_Light`:

- `agents/dqn_agent.py`: mạng NumPy, epsilon-greedy, replay và save/load.
- `agents/agent_manager.py`: thu snapshot, trao đổi thông điệp, tính reward, học và phát action.
- `environment/traffic_environment.py`: reset SUMO, giới hạn episode, tiến mô phỏng và terminal transition.
- `environment/state_builder.py`: vector quan sát cục bộ và láng giềng.
- `environment/reward_calculator.py`: local/global reward, throughput và spillback penalty.
- `environment/action_executor.py`: ánh xạ action sang signal controller.
- `environment/topology.py`: alias, đồ thị láng giềng và corridor hạ lưu; các cấu trúc này hiện khai báo tĩnh.
- `communication/communication_bus.py`: hộp thư trao đổi trong bộ nhớ.
- `training/train_multi_agent.py`: trainer CLI; lưu model ở episode 1, mỗi 10 episode và cuối quá trình train.
- `utils/metrics.py`: định nghĩa và tổng hợp metric.
- `../AI_Control_Traffic_Light_Colab.ipynb`: quy trình Colab; lưu checkpoint sau mỗi episode.
