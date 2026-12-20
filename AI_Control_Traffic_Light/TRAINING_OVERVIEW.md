# Đặc tả AI hiện tại — RL v2 và Masked Double DQN

Đối chiếu working tree ngày 2026-12-17. Tài liệu này thay thế mô tả huấn luyện 41 đầu vào, 4 hành động trước tích hợp. Các giá trị bên dưới lấy từ code và YAML hiện tại. Notebook có thể ghi đè cấu hình khi chạy.

## 1. Phạm vi và thành phần

Năm agent A, B, C, D, M điều khiển các nút TLS được chọn trong một mô phỏng SUMO chung. Mỗi agent có online network, target network và replay buffer riêng. `AgentManager` thu snapshot, trao đổi thông điệp và áp dụng hành động trong cùng tiến trình Python. Communication Bus là in-memory. Kiến trúc không có centralized critic hay QMIX.

Ánh xạ tên hiển thị hiện tại là A→Node1, B→Node6, C→Node7, D→Node4, M→Node3. Danh sách nút được kiểm tra với catalog. `environment/topology.py` suy ra corridor và láng giềng từ edge/connection của `Visualize/generated/network_topology_catalog.json`, dừng đường tìm kiếm khi gặp một nút điều khiển khác. Không duy trì danh sách láng giềng cố định trong tài liệu.

## 2. Observation 73 phần tử

`config/settings.py` tính `state_dim = local_state_dim + max_neighbors * neighbor_block_dim = 17 + 4 * 14 = 73`. Phiên bản observation là `rl-v2-link-pcu`.

| Thành phần local | Số phần tử | Cách tạo |
|---|---|---|
| Queue, waiting và occupancy theo North/South/East/West | 12 | Mỗi hướng có 3 giá trị |
| Pha hiện tại | 4 | One-hot NS_GREEN, NS_YELLOW, EW_GREEN, EW_YELLOW |
| Tuổi pha | 1 | `clip(phase_elapsed / max_green_sec, 0, 1)` |

Queue ưu tiên `stopped_pcu`, fallback sang `queue_length_vehicles`. Queue và số xe chờ được biến đổi bằng `log1p(max(0,x)) / log1p(scale)`, với scale mặc định 50 và 30. Kết quả log-scale có thể lớn hơn 1. Occupancy lấy `occupancy_pct / 100` và giới hạn vào [0,1]. Hướng không có dữ liệu được điền 0. `waiting_vehicle_count` có đơn vị xe, không phải giây chờ.

Mỗi block láng giềng có 14 phần tử theo thứ tự của `StateBuilder.neighbor_block`.

| Thành phần | Số phần tử |
|---|---|
| Queue tổng hợp, số xe chờ và occupancy trên các approach liên kết | 3 |
| One-hot pha của bên gửi | 4 |
| Downstream capacity và spillback pressure | 2 |
| One-hot hành động trước của bên gửi | 2 |
| Cờ có láng giềng, cờ có dữ liệu và tuổi pha chuẩn hóa | 3 |

Thông điệp được chọn theo corridor nối receiver với sender. Có tối đa 4 block. Block không có láng giềng được điền 0. Láng giềng có tồn tại nhưng thiếu message vẫn giữ cờ hiện diện ở vị trí 11. Chế độ independent không dùng thông điệp và vẫn giữ vector 73 phần tử với các block láng giềng bằng 0.

Nguồn triển khai là [state_builder.py](environment/state_builder.py) và [topology.py](environment/topology.py).

## 3. Hai hành động và giới hạn pha

| Mã | Hành động |
|---|---|
| 0 | KEEP_CURRENT_PHASE |
| 1 | SWITCH_TO_NEXT_PHASE |

`ActionExecutor.valid_actions` chỉ cho KEEP khi đang ở pha không xanh hoặc có chuyển pha chờ xử lý. Khi ở pha xanh ổn định, elapsed nhỏ hơn 10 giây chỉ cho KEEP, elapsed từ 60 giây trở lên chỉ cho SWITCH, còn khoảng giữa cho cả hai. SWITCH yêu cầu trục xanh còn lại qua `SumoSignalController.force_phase`, sử dụng logic chuyển pha của controller. Hành động không hợp lệ được đổi sang một hành động hợp lệ trước khi lưu transition.

Adaptive mode bật manual hold và tắt emergency preemption trong action executor. Các giới hạn này mô tả logic hiện có và không phải chứng nhận an toàn cho điều khiển đèn ngoài thực địa.

Nguồn triển khai là [action_executor.py](environment/action_executor.py).

## 4. Reward hiện tại

Đặt `c_i(t)` bằng tổng stopped-PCU trên các hướng của nút i, chia cho `max_queue_veh=50`. Đặt `C(t)` bằng trung bình `c_i(t)` trên các snapshot đang có.

```text
r_local_i = local_w_queue * (c_i(t-1) - c_i(t))
            - switch_penalty * switched
r_global  = global_w_queue * (C(t-1) - C(t)) - spillback_penalty
r_coop_i  = local_reward_weight * r_local_i
            + global_reward_weight * r_global
r_ind_i   = r_local_i
```

Hệ số mặc định lần lượt là `local_w_queue=1`, `global_w_queue=1`, `switch_penalty=0.02`, `local_reward_weight=0.5`, `global_reward_weight=0.5`.

Spillback được tính trên tập receiving approach duy nhất của các corridor có source trong snapshot. Occupancy chuẩn hóa thành tỷ lệ, vượt threshold 0.7 sẽ tạo ramp bình phương `max(0,occ-0.7)^2 / (1-0.7)^2`. Tổng được chia cho số approach đo được và nhân `spillback_weight=0.1`. Approach thiếu dữ liệu được bỏ qua. Việc tính này bao phủ các corridor suy ra từ catalog hiện tại.

Counter xe thoát mạng vẫn được theo dõi cho throughput và metrics. Các tham số throughput trong phương thức reward không được dùng để cộng thưởng throughput trực tiếp. Không dùng lại công thức cũ gồm tổng phạt q/w/h và thưởng ΔT để mô tả bản này.

Nguồn triển khai là [reward_calculator.py](environment/reward_calculator.py).

## 5. Masked Double DQN

MLP NumPy chạy trên CPU có cấu trúc `73 → 128/ReLU → 64/ReLU → 32/ReLU → 2 Q-values`. Mỗi agent chọn hành động hợp lệ bằng epsilon-greedy khi train. Khi greedy inference, agent chọn Q-value lớn nhất trong mask.

```text
a* = argmax over valid next actions of Q_online(next_state, action)
y  = reward + (1 - done) * gamma * Q_target(next_state, a*)
```

Code dùng Huber loss với ngưỡng 1 và Adam, learning rate 0.001. Target network được soft update sau mỗi lần replay thành công với `tau=0.005`. `gamma=0.95`, batch size 64, replay capacity 50000 transition mỗi agent.

Epsilon mặc định giảm tuyến tính từ 1.0 xuống 0.05 theo 100000 lần quyết định của từng agent. Vòng train hiện tại tăng bộ đếm trong `act`, không dùng lịch giảm epsilon theo episode để mô tả hành vi chính. API target-copy và decay epsilon cũ vẫn tồn tại cho tương thích.

Transition lưu observation, hành động đã áp dụng, reward, next observation, done và next action mask. Kết thúc thật dừng bootstrap. Hết giới hạn thời gian được đánh dấu truncated và vẫn bootstrap. Observation cuối hoàn thiện transition trước đó mà không phát hành động mới.

Nguồn triển khai là [dqn_agent.py](agents/dqn_agent.py) và [agent_manager.py](agents/agent_manager.py).

## 6. Cấu hình và vòng train

| Giá trị | YAML hiện tại |
|---|---|
| Số episode | 1000 |
| Hết episode | 420 simulation seconds |
| Warm-up | 120 simulation seconds |
| SUMO step trong môi trường train | 0.1 giây |
| Khoảng quyết định | 5 giây |
| Seed gốc | 42 |
| Observation | 73 giá trị, `rl-v2-link-pcu` |
| Action | 2 |

CLI `train_multi_agent` mặc định chọn mode independent, dù YAML có trường `training_mode=cooperative`. Truyền `--mode cooperative` khi muốn train cooperative. CLI cho phép ghi đè số episode, seed, thời lượng và warm-up. Seed mỗi episode là seed gốc cộng chỉ số episode.

Môi trường dùng cùng fixed-policy warm-up trước khi bật scenario/controller cần đánh giá. Số micro-step mỗi lần quyết định là `ceil(decision_interval_sec / actual_step_length)`. Reset tạo backend mới, giữ trọng số/replay/optimizer trong phiên train và reset trạng thái ngắn hạn của episode.

Curriculum tùy chọn đi qua normal, peak với demand scale 0.35, peak đầy đủ, rồi xen kẽ rain/incident. Demand scaling giữ logic baseline ownership của backend. Không đồng nhất SUMO step, decision step và số sample được ghi trong metrics.

```powershell
Set-Location D:\DO_AN_TTTN_v1\Smart_Data_Models
python -m AI_Control_Traffic_Light.training.train_multi_agent --mode cooperative --episodes 100 --curriculum
```

Lệnh trên khởi chạy huấn luyện thực và không được thực thi trong lần cập nhật tài liệu này. Xem [train_multi_agent.py](training/train_multi_agent.py) và [traffic_environment.py](environment/traffic_environment.py).

## 7. Checkpoint và live inference

Mỗi agent cần `.npz` chứa weights và `.meta.json` chứa agent identity, kích thước, hidden layers, observation version, epsilon và decision count. File `.keras` có thể chỉ là marker rỗng. Loader kiểm tra đủ cặp file, key/shape/finite weights và metadata tương thích. Target được đồng bộ từ online sau load. Replay buffer và Adam state không được lưu, vì vậy warm start không khôi phục nguyên trạng phiên train.

Runtime chọn `RL_MODELS_DIR`, mặc định `AI_Control_Traffic_Light/models`. Checkpoint 41-input/4-action không tương thích. Thiếu hoặc sai checkpoint làm activation thất bại và giữ control mode trước đó.

Windows `task sumo-ai` dùng shared run archive và khởi tạo ADAPTIVE. Giao diện gửi thay đổi control mode qua Spring. `/rl/status` là telemetry đọc trạng thái agent. Live inference không đồng nghĩa với huấn luyện hoặc bằng chứng policy tốt hơn.

## 8. Đánh giá và giới hạn kết luận

`training/evaluate.py` hỗ trợ fixed, actuated, max_pressure, independent và cooperative trên các cặp scenario/seed. Mặc định dùng normal/peak/rain và seeds 101/202/303. Policy train phải được cung cấp đúng thư mục. Kết quả gồm JSON mỗi episode, CSV và mean/std theo nhóm. Chưa có khoảng tin cậy hoặc kiểm định thống kê trong script này.

Metrics train/evaluation lấy từ `utils/metrics.py`. Chúng không tự động trở thành publication Gold OFFICIAL. Đặc biệt `avg_waiting` mô tả số xe chờ theo sample, còn completed-trip travel time và waiting vehicle-seconds là các đại lượng khác.

Workflow `task experiment:pair` dùng full pipeline V1, Fixed rồi Adaptive, seed 42, warm-up 120 s, cutoff 420 s và step 0.01 s. Nó khác môi trường train mặc định 0.1 s. Điều kiện tương thích được API so sánh kiểm tra qua manifest, network, route provenance, demand, seed và measurement settings.

Bằng chứng một cặp OFFICIAL và queue PARTIAL được ghi trong [AI_V2_INTEGRATION.md](../docs/shared/AI_V2_INTEGRATION.md). Một cặp phù hợp cho báo cáo kết quả cặp đó. Kết luận tổng quát cần nhiều seed/scenario và công bố chất lượng đo. Tài liệu này mô tả implementation, không bổ sung kết quả huấn luyện, mô phỏng hoặc benchmark mới.
