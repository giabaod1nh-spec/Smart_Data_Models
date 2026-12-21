# Mạng DQN điều khiển đèn tín hiệu: chuẩn hóa dữ liệu, xây dựng mô hình, chọn hyperparameter

Tài liệu mô tả **RL v2** (`observation_version = rl-v2-link-pcu`), tức phiên bản đang chạy trong source hiện tại. Mọi thông số dưới đây được đối chiếu trực tiếp với code.

> **Lưu ý:** [TRAINING_OVERVIEW.md](TRAINING_OVERVIEW.md) mô tả bản **RL v1 cũ** (41 đầu vào, 4 hành động, DQN thường, MSE, copy cứng target mỗi 10 episode). Khi viết báo cáo, dùng các thông số trong tài liệu này.

| File | Nội dung |
|---|---|
| [config/rl_parameters.yaml](config/rl_parameters.yaml) | Giá trị hyperparameter |
| [config/settings.py](config/settings.py) | Giá trị mặc định, kiểm tra kích thước state/action |
| [environment/state_builder.py](environment/state_builder.py) | Chuẩn hóa và ghép vector state |
| [environment/reward_calculator.py](environment/reward_calculator.py) | Hàm reward |
| [environment/action_executor.py](environment/action_executor.py) | Hành động và action mask |
| [agents/dqn_agent.py](agents/dqn_agent.py) | Mạng MLP, Adam, Double DQN, replay, lưu/nạp model |
| [agents/agent_manager.py](agents/agent_manager.py) | Vòng quan sát → học → quyết định → hành động |
| `../Visualize/observation/snapshot_provider.py` | Tính chỉ số giao thông từ dữ liệu thô SUMO |

---

## 1. Tổng quan

- **5 agent độc lập** `A, B, C, D, M`, ứng với 5 giao lộ có đèn trong mạng SUMO. Mỗi agent có mạng online, mạng target và replay buffer riêng; **không chia sẻ trọng số**.
- **Thuật toán:** Masked Double DQN + Huber loss + cập nhật mềm mạng target (Polyak).
- **Chế độ `cooperative`:** agent nhận thông điệp từ giao lộ láng giềng và học với reward trộn 50% cục bộ + 50% toàn mạng. Chế độ `independent` chỉ dùng thông tin và reward cục bộ.
- Mạng neural, lan truyền ngược và Adam được **viết tay bằng NumPy**, chạy trên CPU, không phụ thuộc PyTorch/TensorFlow.

```mermaid
flowchart TD
    A["SUMO / TraCI: xe, vận tốc, loại xe, cảm biến E2, pha đèn"] --> B["Tính chỉ số: stopped_pcu, waiting, occupancy, pha, tuổi pha"]
    B --> C["Chuẩn hóa: log_scale, chia hằng số, one-hot"]
    C --> D["Vector state 73 chiều = 17 cục bộ + 4 x 14 láng giềng"]
    D --> E["MLP 73-128-64-32-2"]
    E --> F["Q(KEEP), Q(SWITCH)"]
    F --> G["Action mask + epsilon-greedy"]
    G --> H["Áp lên đèn SUMO, chạy 5 giây mô phỏng"]
    H --> I["Tính reward, lưu transition vào replay buffer"]
    I --> J["Double DQN target + Huber loss + Adam"]
    J --> K["Soft update mạng target"]
    K --> E
```

---

## 2. Nguồn dữ liệu đầu vào

SUMO chỉ cung cấp **dữ liệu thô**. Các chỉ số giao thông do tầng quan sát của đồ án tự tính, trong `Visualize/observation/snapshot_provider.py`.

| Dữ liệu thô từ SUMO (TraCI) | Hàm |
|---|---|
| Danh sách xe trên từng làn | `traci.lane.getLastStepVehicleIDs` |
| Vận tốc từng xe | `traci.vehicle.getSpeed` |
| Loại xe | `traci.vehicle.getTypeID` |
| Độ chiếm dụng cảm biến vùng E2 | `traci.lanearea.getLastStepOccupancy` |
| Pha đèn, thời gian pha đã chạy | Bộ điều khiển tín hiệu của backend |

Các chỉ số được tính cho **từng hướng tiếp cận** (North / South / East / West):

| Chỉ số | Cách tính | Ý nghĩa |
|---|---|---|
| `waiting_vehicle_count` | Đếm số xe có vận tốc < `HALTING_SPEED_MS = 0.1 m/s` | Số **xe** đang dừng (không phải thời gian chờ tính bằng giây) |
| `stopped_pcu` | Cộng hệ số PCU của các xe đang dừng | Không gian mặt đường bị xe dừng chiếm, quy về xe con chuẩn |
| `occupancy_pct` | Trung bình occupancy cảm biến E2 các làn trong hướng, đơn vị % | Mức độ đầy của làn đường (tính cả xe chạy chậm) |

Hệ số PCU lấy từ `pcu_runtime` trong `Visualize/configuration/model_parameters.yaml`:

| Loại xe | PCU | Nguồn |
|---|---:|---|
| `motorcycle` | 0.24 | Chu & Sano (EASTS 2003) |
| `car` | 1.0 | TCVN 13592:2022 |
| `bus`, `truck`, `container`, `firetruck` | 2.5 | Quy đổi gần đúng theo TCVN 13592:2022 |
| `ambulance`, `police` | 1.0 | Xem như ô tô con |

Ví dụ: đang dừng 10 xe máy + 2 ô tô + 1 xe buýt thì `waiting_vehicle_count = 13`, còn `stopped_pcu = 10×0.24 + 2×1 + 1×2.5 = 6.9`.

---

## 3. Chuẩn hóa dữ liệu input

### 3.1. Vì sao cần chuẩn hóa
Các chỉ số thô có đơn vị và độ lớn rất khác nhau: PCU có thể lên hàng trăm, occupancy tính theo %, pha đèn là nhãn chữ. Mạng neural cần đầu vào là số thực có độ lớn tương đương (khoảng `[0, 1]`). Nếu không, đặc trưng có giá trị lớn sẽ lấn át các đặc trưng khác và gradient mất ổn định.

### 3.2. Công thức cho từng đặc trưng

| Đặc trưng | Công thức | Kiểu | Lý do |
|---|---|---|---|
| `stopped_pcu` | $\dfrac{\ln(1+x)}{\ln(1+50)}$ | Logarit | Hàng chờ phân phối lệch phải. Không cắt ở 1 nên vẫn phân biệt được mức tắc nặng |
| `waiting_vehicle_count` | $\dfrac{\ln(1+x)}{\ln(1+30)}$ | Logarit | Như trên, mốc 30 xe |
| `occupancy_pct` | $\mathrm{clip}(x/100,\ 0,\ 1)$ | Tuyến tính | Vốn bị chặn trong 0–100%, chỉ đổi đơn vị |
| Pha đèn | One-hot `[NS_GREEN, NS_YELLOW, EW_GREEN, EW_YELLOW]` | Mã hóa phân loại | Pha là nhãn, không có thứ tự. Không mã hóa thành 0/1/2/3 |
| `phase_elapsed` (giây) | $\mathrm{clip}(x/60,\ 0,\ 1)$ | Tuyến tính | 60s = `max_green_sec` |
| Hành động trước của láng giềng | One-hot `[KEEP, SWITCH]` | Mã hóa phân loại | |
| Hướng không tồn tại (giao lộ 3 nhánh) | Điền `0` | Padding | Giữ kích thước vector cố định |

Nếu snapshot không có `stopped_pcu`, code dùng `queue_length_vehicles` thay thế.

### 3.3. Hàm `log_scale`

```python
def log_scale(value, scale):
    return float(np.log1p(max(0.0, value)) / np.log1p(scale))
```

`log1p(x) = ln(1 + x)`, nên `x = 0` cho ra 0 (tránh `ln 0 = −∞`).

| $x$ (PCU) | `clip(x/50, 0, 1)` | `log_scale(x, 50)` |
|---:|---:|---:|
| 0 | 0.00 | 0.00 |
| 10 | 0.20 | 0.61 |
| 25 | 0.50 | 0.83 |
| 50 | 1.00 | 1.00 |
| 100 | 1.00 (bão hòa) | 1.17 |
| 200 | 1.00 (bão hòa) | 1.35 |

Ưu điểm so với chia tuyến tính rồi cắt:
1. **Không bão hòa:** kẹt 50 xe và 200 xe cho ra giá trị khác nhau, mạng vẫn phân biệt được mức độ tắc.
2. **Nén giá trị lớn:** số hàng trăm chỉ còn khoảng 1.0–1.4, cùng độ lớn với các đặc trưng khác.
3. **Nhạy ở vùng hàng chờ mới hình thành:** đường log dốc gần 0, giúp phát hiện sớm sự khác biệt giữa 0, 2, 5, 10 xe.

### 3.4. Chuẩn hóa bằng hằng số cố định
Đồ án **không** dùng Z-score hay BatchNorm (cần thống kê trung bình/độ lệch chuẩn của dữ liệu). Các mốc `50`, `30`, `100`, `60` là hằng số cấu hình:
- Trong RL, phân phối dữ liệu thay đổi liên tục theo chính sách, thống kê tính trước sẽ nhanh chóng lệch.
- Lúc train và lúc chạy thật dùng cùng công thức, không phải lưu tham số chuẩn hóa vào checkpoint.

> `utils/state_normalizer.py` là bản chuẩn hóa cũ của v1 (chia rồi cắt ở 1). File này không còn được dùng.

### 3.5. Ví dụ tính tay: hướng North của giao lộ A

| Đặc trưng | Giá trị thô | Sau chuẩn hóa |
|---|---|---|
| `stopped_pcu` | 6.9 | $\ln 7.9 / \ln 51 = 2.067 / 3.932 \approx 0.526$ |
| `waiting_vehicle_count` | 13 | $\ln 14 / \ln 31 = 2.639 / 3.434 \approx 0.769$ |
| `occupancy_pct` | 42.5% | 0.425 |
| Pha | `EW_GREEN` | `[0, 0, 1, 0]` |
| `phase_elapsed` | 18 s | 0.3 |

---

## 4. Vector state 73 chiều

$$\text{state\_dim} = \text{local\_state\_dim} + \text{max\_neighbors} \times \text{neighbor\_block\_dim} = 17 + 4 \times 14 = 73$$

### 4.1. Khối cục bộ: 17 chiều (`local_vector`)

| Index | Thành phần | Số chiều |
|---|---|---:|
| 0–2 | North: PCU, waiting, occupancy | 3 |
| 3–5 | South: PCU, waiting, occupancy | 3 |
| 6–8 | East: PCU, waiting, occupancy | 3 |
| 9–11 | West: PCU, waiting, occupancy | 3 |
| 12–15 | Pha đèn one-hot | 4 |
| 16 | `phase_elapsed / 60` | 1 |

### 4.2. Khối láng giềng: 4 × 14 = 56 chiều (`neighbor_block`)

**Thông điệp theo liên kết:** danh sách hành lang (`CORRIDORS`) được suy ra tự động bằng BFS trên catalog mạng đường SUMO ([environment/topology.py](environment/topology.py)). Khi nút $u$ gửi thông điệp cho láng giềng $v$, $u$ chỉ tổng hợp các hướng tiếp cận nhận xe từ $v$, để $v$ biết chính xác đoạn đường mình sắp xả xe vào đang đầy đến đâu.

| Vị trí | Thành phần | Số chiều |
|---|---|---:|
| 0 | `log_scale(tổng stopped_pcu, 50)` trên các hướng liên kết | 1 |
| 1 | `log_scale(tổng waiting, 30)` | 1 |
| 2 | Occupancy trung bình | 1 |
| 3–6 | Pha đèn của láng giềng (one-hot) | 4 |
| 7 | `downstream_capacity` $= 1 - \max(\text{occ})$ | 1 |
| 8 | `spillback_pressure` $= \max(\text{occ})$ | 1 |
| 9–10 | Hành động trước của láng giềng (one-hot) | 2 |
| 11 | `has_neighbor`: slot này có láng giềng thật | 1 |
| 12 | `has_data`: có dữ liệu hướng liên kết | 1 |
| 13 | `min(1, phase_elapsed / 60)` của láng giềng | 1 |

- Có 4 slot vì MLP cần đầu vào kích thước cố định. Nút có ít láng giềng hơn được điền `0` ở các slot còn lại.
- Láng giềng tồn tại nhưng chưa có thông điệp: khối toàn `0` trừ `has_neighbor = 1`.
- Chế độ `independent`: cả 4 khối đều là `0`.
- Hai cờ `has_neighbor` và `has_data` giúp mạng phân biệt "không có láng giềng" với "láng giềng đang trống xe".

### 4.3. Thứ tự phải cố định
Mạng học trọng số gắn với từng vị trí trong vector. Đổi thứ tự hoặc kích thước là phải train lại. Vì vậy checkpoint lưu `observation_version`, `state_dim`, `action_size`, `hidden_layers`, và `load()` từ chối model không khớp.

### 4.4. So với v1
v1 dùng `17 + 2 × 12 = 41` chiều: chỉ 2 slot láng giềng, mỗi khối bị cắt còn 12 chiều nên thiếu `phase_elapsed`, `has_neighbor`, `has_data`.

---

## 5. Hành động và action mask

| Mã | Hành động |
|---:|---|
| 0 | `KEEP_CURRENT_PHASE`: giữ pha hiện tại |
| 1 | `SWITCH_TO_NEXT_PHASE`: chuyển giữa `NS_GREEN` và `EW_GREEN`, qua pha vàng |

Mask hành động hợp lệ (`valid_actions`):

| Điều kiện | Hành động hợp lệ |
|---|---|
| Đang pha vàng hoặc đang chờ chuyển pha | `{KEEP}` |
| Pha xanh, `phase_elapsed < 10 s` | `{KEEP}` |
| Pha xanh, `phase_elapsed ≥ 60 s` | `{SWITCH}` |
| Pha xanh, trong `[10 s, 60 s)` | `{KEEP, SWITCH}` |

Mask được dùng ở **cả ba nơi**: khi chọn hành động (cả lúc ngẫu nhiên lẫn tham lam), khi lưu transition (`next_mask`), và khi tính target Double DQN (hành động không hợp lệ bị gán $-\infty$). Nhờ vậy agent không bao giờ vi phạm ràng buộc an toàn, và target không bootstrap từ hành động bị cấm.

Lý do chỉ dùng 2 hành động: `KEEP` lặp lại mỗi 5 giây đã tương đương gia hạn xanh, nên các hành động `EXTEND_5S/10S` của v1 là dư thừa. Không gian hành động nhỏ giúp mạng hội tụ nhanh hơn.

---

## 6. Hàm reward

Chi phí hàng chờ chuẩn hóa của giao lộ $i$:
$$C_i(t) = \frac{\sum_{d} \text{stopped\_pcu}_{i,d}(t)}{50}$$

**Reward cục bộ** (dạng chênh lệch, thưởng khi hàng chờ giảm):
$$r_{\text{local},i} = 1.0 \cdot \big(C_i(t-1) - C_i(t)\big) - 0.02 \cdot \mathbb{1}[a_{i,t-1} = \text{SWITCH}]$$

**Phạt spillback** trên tập $E$ các hướng nhận xe `(nút hạ lưu, hướng)` duy nhất trong `CORRIDORS`:
$$P_{\text{spill}} = 0.1 \cdot \frac{1}{|E|} \sum_{e \in E} \left(\frac{\max(0,\ \text{occ}_e - 0.7)}{1 - 0.7}\right)^2$$

**Reward toàn mạng**, với $\bar C$ là trung bình $C_i$ của các giao lộ:
$$r_{\text{global}} = 1.0 \cdot \big(\bar C(t-1) - \bar C(t)\big) - P_{\text{spill}}$$

**Reward dùng để học:**
- `cooperative`: $r_i = 0.5\, r_{\text{local},i} + 0.5\, r_{\text{global}}$
- `independent`: $r_i = r_{\text{local},i}$

Lý do thiết kế:
- **Dạng chênh lệch** thay vì $-\text{hàng chờ}$: nút đông xe không bị phạt nặng thường trực, agent được thưởng/phạt đúng theo tác động của hành động vừa rồi.
- **Phạt bậc hai từ ngưỡng 70%:** tăng mượt theo mức độ đầy, báo hiệu sớm trước khi tắc cứng. Mỗi hướng nhận xe chỉ tính một lần, không đếm trùng.
- **Trộn 50/50:** cân bằng giữa trách nhiệm riêng (dễ quy công cho từng agent) và hợp tác toàn mạng (tránh xả xe ích kỷ sang nút hạ lưu).

---

## 7. Xây dựng mô hình (Q-Network)

### 7.1. Kiến trúc (`MLPNetwork`)

```text
Input x (73)
  → Dense 128 + ReLU
  → Dense 64  + ReLU
  → Dense 32  + ReLU
  → Dense 2   (tuyến tính)
Output: [Q(s, KEEP), Q(s, SWITCH)]
```

| Lớp | $W$ | $b$ | Tham số |
|---|---|---:|---:|
| 1 | 73 × 128 | 128 | 9 472 |
| 2 | 128 × 64 | 64 | 8 256 |
| 3 | 64 × 32 | 32 | 2 080 |
| Ra | 32 × 2 | 2 | 66 |
| **Tổng** | | | **19 874** |

Mỗi agent có 2 mạng giống hệt nhau (online và target).

- **Hình phễu 128 → 64 → 32:** nén dần 73 đặc trưng thành các đặc trưng trừu tượng hơn.
- **ReLU** $\max(0, z)$: tính nhanh, ít triệt tiêu gradient.
- **Lớp ra tuyến tính:** Q-value là tổng reward kỳ vọng, có thể âm hoặc dương, không được ép bằng sigmoid/softmax.
- **2 nút ra:** một lần forward cho Q của cả hai hành động.

### 7.2. Khởi tạo trọng số (He)

```python
W = np.random.randn(fan_in, fan_out) * np.sqrt(2.0 / fan_in)
b = 0
```

Phương sai $2/\text{fan\_in}$ được thiết kế cho ReLU, giữ cho tín hiệu không tắt dần hay bùng nổ qua các lớp.

### 7.3. Lan truyền thuận

$$h_1 = \mathrm{ReLU}(xW_1 + b_1),\quad h_2 = \mathrm{ReLU}(h_1W_2 + b_2),\quad h_3 = \mathrm{ReLU}(h_2W_3 + b_3),\quad Q = h_3W_4 + b_4$$

---

## 8. Huấn luyện

Không có nhãn đúng sẵn. Nhãn (target) được tạo từ reward và mạng target.

1. **Quan sát** snapshot 5 giao lộ, tính mask, reward của hành động trước, gửi/nhận thông điệp láng giềng, dựng state $s_t$.
2. **Lưu transition** $(s_{t-1}, a_{t-1}, r_t, s_t, \text{done}, \text{mask}_t)$ vào replay buffer.
   - `done = terminated and not truncated`: hết giờ mô phỏng (truncation) **không** được coi là trạng thái kết thúc, nên vẫn giữ phần $\gamma Q(s')$.
3. **Replay:** khi buffer có ≥ 64 mẫu, lấy ngẫu nhiên 64 mẫu.
4. **Target Double DQN:** mạng online chọn hành động, mạng target chấm điểm.
   $$a^* = \arg\max_{a \in \text{mask}'} Q_{\text{online}}(s', a), \qquad y = r + (1-\text{done}) \cdot 0.95 \cdot Q_{\text{target}}(s', a^*)$$
5. **Huber loss** trên hành động đã thực hiện:
   $$\delta = Q_{\text{online}}(s,a) - y,\qquad L = \begin{cases}\tfrac12\delta^2 & |\delta|\le 1\\ |\delta|-\tfrac12 & |\delta|>1\end{cases}$$
   Gradient đầu ra được cắt trong `[-1, 1]` rồi chia cho 64. Nút Q của hành động không chọn có gradient 0.
6. **Lan truyền ngược + Adam:**
   $$\nabla W_i = a_{i-1}^\top \delta_i,\qquad \delta_{i-1} = (\delta_i W_i^\top)\odot \mathbb{1}[a_{i-1}>0]$$
7. **Soft update mạng target:**
   $$\theta_{\text{target}} \leftarrow 0.995\,\theta_{\text{target}} + 0.005\,\theta_{\text{online}}$$
8. **Chọn hành động mới** bằng ε-greedy trên tập hợp lệ, áp lên đèn SUMO, chạy thêm 5 giây mô phỏng, lặp lại.

Một episode: 120 s warm-up bằng đèn cố định (như nhau cho mọi chế độ), sau đó agent điều khiển đến giây 420, tức **60 lần quyết định** mỗi agent.

**Curriculum** (bật bằng `--curriculum`), chia theo tỉ lệ số episode:

| Chặng | Kịch bản | `demand_scale` |
|---|---|---:|
| 0–25% | `normal` | 1.0 |
| 25–50% | `peak` | 0.35 |
| 50–75% | `peak` | 1.0 |
| 75–100% | xen kẽ `rain` / `incident` | 1.0 |

**Khi chạy thật (ADAPTIVE):** `greedy = True`, không khám phá ngẫu nhiên, không lưu buffer, không cập nhật trọng số; ra quyết định mỗi 5 giây mô phỏng.

**Lưu model:** trọng số mạng online trong `agent_<id>.npz`, metadata (`epsilon`, `decision_steps`, `state_dim`, `action_size`, `hidden_layers`, `observation_version`) trong `agent_<id>.meta.json`. Không lưu replay buffer và trạng thái Adam; khi nạp, target được copy từ online.

---

## 9. Hyperparameter

Quy đổi để hiểu độ lớn: mỗi bước quyết định = **5 giây**, mỗi episode = **60 bước**, giảm **1 PCU** hàng chờ tại một nút thì reward cục bộ **+0.02**.

### 9.1. Cốt lõi Q-Learning

**`gamma = 0.95`**: hệ số chiết khấu.
- Tầm nhìn hiệu dụng $1/(1-\gamma) = 20$ bước ≈ 100 s. Một reward mất nửa giá trị sau ≈ 13.5 bước ≈ 68 s.
- Phù hợp với chu kỳ đèn 60–120 s: agent thấy được hệ quả của việc đổi pha lên hàng chờ trong khoảng một chu kỳ, kể cả xe đổ sang nút hạ lưu.
- Quá nhỏ (0.5): agent "cận thị", đảo pha liên tục. Quá lớn (0.999): tầm nhìn vượt độ dài episode, target dao động, khó hội tụ.

### 9.2. Tối ưu hóa

| Tham số | Giá trị | Giải thích | Quá nhỏ | Quá lớn |
|---|---|---|---|---|
| `learning_rate` | 0.001 | Bước cập nhật của Adam, giá trị mặc định khuyến nghị | Học rất chậm | Dao động, phân kỳ, có thể ra NaN (code báo lỗi `Non-finite training loss`) |
| `batch_size` | 64 | Số mẫu mỗi lần cập nhật. Bắt đầu học sau khoảng 1 episode | Gradient nhiễu | Chậm trên CPU, chờ lâu mới bắt đầu học |
| Adam `β₁, β₂, ε` (viết cứng) | 0.9, 0.999, 1e-8 | Bộ giá trị chuẩn của Adam: momentum ~10 bước, chuẩn hóa theo bình phương gradient ~1000 bước, chống chia 0 | | |
| Huber `δ` (viết cứng) | 1 | Ngưỡng chuyển từ loss bình phương sang tuyến tính. Hợp lý vì reward mỗi bước cỡ 0.01–0.5 | | |

### 9.3. Khám phá (ε-greedy)

| Tham số | Giá trị | Giải thích |
|---|---|---|
| `epsilon_start` | 1.0 | Ban đầu chọn hoàn toàn ngẫu nhiên để thu trải nghiệm đa dạng |
| `epsilon_min` | 0.05 | Luôn giữ 5% khám phá |
| `epsilon_decay_steps` | 100 000 | Số lần quyết định để ε giảm tuyến tính từ 1.0 về 0.05 |

$$\varepsilon = 1.0 - 0.95 \cdot \min\left(1, \frac{\text{decision\_steps}}{100\,000}\right)$$

Giảm quá nhanh: agent sớm tin vào mạng còn non và kẹt ở chính sách kém. Giảm quá chậm: tốn nhiều episode mà vẫn chủ yếu hành động ngẫu nhiên.

> **Cần lưu ý:** với 60 bước/episode, sau `num_episodes = 1000` ε mới giảm xuống ≈ **0.43**; cần khoảng **1 667 episode** để ε về 0.05. Theo `docs/shared/AI_V2_INTEGRATION.md`, checkpoint hiện dùng được train 14 400 lần quyết định (≈ 240 episode), nên theo công thức thì ε lúc kết thúc ≈ **0.86**. Khi train lại, nên đặt `epsilon_decay_steps` khoảng **30 000–40 000** để ε chạm 0.05 ở khoảng 50–65% tổng số episode.

### 9.4. Replay buffer và mạng target

**`memory_size = 50000`** (mỗi agent): chứa khoảng 833 episode gần nhất, đủ giữ dữ liệu của cả 4 chặng curriculum cùng lúc, giảm hiện tượng quên kiến thức cũ.
- Quá nhỏ (1 000 ≈ 17 episode): mẫu tương quan mạnh, dễ quên.
- Quá lớn: giữ quá nhiều mẫu từ chính sách ngẫu nhiên ban đầu, tốn RAM.

**`target_tau = 0.005`**: mạng target nhích 0.5% về phía online sau mỗi lần cập nhật. Hằng số thời gian $1/\tau = 200$ lần cập nhật ≈ 3.3 episode.
- Quá nhỏ (0.0001): target gần như đứng yên, học chậm.
- Quá lớn (0.5): target bám sát online, mất tác dụng ổn định, dễ phân kỳ.

### 9.5. Kiến trúc

| Tham số | Giá trị | Giải thích |
|---|---|---|
| `hidden_layers` | [128, 64, 32] | ~19 900 tham số: đủ biểu diễn quan hệ phi tuyến giữa 73 đặc trưng, đủ nhẹ để chạy NumPy trên CPU trong vòng lặp SUMO |
| `action_size` | 2 | KEEP / SWITCH |
| `local_state_dim` | 17 | Kích thước khối cục bộ |
| `max_neighbors` | 4 | Số slot láng giềng |
| `neighbor_block_dim` | 14 | Kích thước một khối láng giềng |

`action_size`, `local_state_dim`, `neighbor_block_dim` bị `load_rl_config()` khóa ở `2 / 17 / 14`. Đây là định nghĩa state/action, không phải tham số để tinh chỉnh; thay đổi là phải train lại.

### 9.6. Chuẩn hóa

| Tham số | Giá trị | Giải thích |
|---|---|---|
| `max_queue_veh` | 50 | Mốc `log_scale` của `stopped_pcu`, đồng thời là mẫu số trong chi phí reward $C = \sum \text{PCU}/50$ |
| `max_waiting` | 30 | Mốc `log_scale` của `waiting_vehicle_count` |

Không phải giới hạn cứng, vì `log_scale` cho phép vượt 1. Mốc quá nhỏ: phần lớn giá trị vượt 1, vùng thông thường bị nén chặt. Mốc quá lớn: mọi giá trị sát 0, khó phân biệt.

### 9.7. Môi trường và thời gian

| Tham số | Giá trị | Giải thích |
|---|---|---|
| `decision_interval_sec` | 5.0 | Chu kỳ ra quyết định. Ngắn quá: hành động chưa kịp tác động, reward nhiễu. Dài quá: phản ứng chậm |
| `min_green_sec` | 10.0 | Xanh tối thiểu (mask), đảm bảo an toàn và cho xe kịp xả |
| `max_green_sec` | 60.0 | Xanh tối đa (mask), chống bỏ đói hướng cắt ngang; mẫu số chuẩn hóa tuổi pha |
| `sumo_step_length` | 0.1 | Bước mô phỏng khi train; 50 bước SUMO cho mỗi lần quyết định. Chạy live và thực nghiệm chính thức dùng 0.01 |
| `episode_seconds` | 420.0 | Thời điểm kết thúc episode |
| `warmup_seconds` | 120.0 | Chạy đèn cố định trước khi agent điều khiển; phần học là [120, 420) |
| `num_episodes` | 1000 | Số episode mặc định |
| `seed` | 42 | Episode $k$ dùng seed $42 + k$: lưu lượng khác nhau giữa các episode nhưng tái lập được |
| `training_mode` | cooperative | `cooperative` hoặc `independent` |

### 9.8. Reward

| Tham số | Giá trị | Giải thích |
|---|---|---|
| `local_w_queue` | 1.0 | Trọng số phần giảm hàng chờ cục bộ |
| `global_w_queue` | 1.0 | Trọng số phần giảm hàng chờ trung bình toàn mạng |
| `switch_penalty` | 0.02 | Tương đương giảm **1 PCU**: chỉ nên đổi pha khi lợi ích lớn hơn 1 PCU. Quá lớn: agent lười đổi pha, giữ xanh đến khi mask bắt buộc. Quá nhỏ: đổi pha liên tục, mất thời gian pha vàng |
| `spillback_occ_threshold` | 0.7 | Bắt đầu phạt khi làn nhận xe hạ lưu đầy trên 70%, đủ sớm để phòng tránh |
| `spillback_weight` | 0.1 | Phạt tối đa khi mọi làn nhận xe đầy 100%, tương đương hàng chờ trung bình mỗi nút tăng **5 PCU**. Quá lớn: agent sợ xả xe. Quá nhỏ: bỏ qua tắc lan ngược |
| `local_reward_weight` | 0.5 | Trộn reward cục bộ |
| `global_reward_weight` | 0.5 | Trộn reward toàn mạng. Tăng phần này thì hợp tác tốt hơn nhưng tín hiệu học nhiễu hơn |

### 9.9. Tham số cũ không còn tác dụng
Trong `config/settings.py`, hai tham số được ghi chú `legacy API only`:
- `epsilon_decay = 0.995`: giảm ε theo cấp số nhân mỗi episode (v1), đã thay bằng `epsilon_decay_steps`.
- `target_update_frequency = 10`: copy cứng target mỗi 10 episode (v1), đã thay bằng `target_tau`.

### 9.10. Nguồn gốc các giá trị
Phần lớn là **giá trị mặc định phổ biến trong tài liệu DQN** (γ, learning rate, batch size, τ, bộ tham số Adam) hoặc **lựa chọn theo ý nghĩa giao thông** (min/max green, chu kỳ 5 giây, ngưỡng 70%, hệ số PCU theo TCVN). Repo **chưa có thực nghiệm dò tham số** (grid search, ablation). Khi trình bày, nên giải thích theo giá trị chuẩn trong tài liệu và các phép quy đổi vật lý ở trên, không nên nói là đã tối ưu bằng thực nghiệm.

---

## 10. Giới hạn và hướng phát triển

1. **Chưa có centralized critic / phân rã giá trị** (QMIX, VDN, MAPPO). Phối hợp hiện chỉ qua thông điệp láng giềng và reward toàn mạng, nên vẫn còn tính không dừng khi 5 agent cùng học.
2. **Replay lấy mẫu đều**, chưa dùng Prioritized Experience Replay để ưu tiên các tình huống tắc nghẽn hiếm.
3. **MLP NumPy trên CPU:** nhẹ, độ trễ suy luận thấp, dễ tích hợp runtime; nhưng muốn dùng mạng lớn hơn hay Graph Neural Network thì cần chuyển sang PyTorch/GPU.
4. **Checkpoint không lưu replay buffer và trạng thái Adam**, nên train tiếp từ checkpoint không khôi phục chính xác phiên train cũ.
5. **Lịch giảm ε dài hơn số episode mặc định** (mục 9.3).
6. **Chưa dò hyperparameter** bằng thực nghiệm (mục 9.10).
