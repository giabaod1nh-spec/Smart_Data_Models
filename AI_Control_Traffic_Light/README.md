# Cooperative Multi-Agent Masked Double DQN — RL v2

Đặc tả implementation hiện hành nằm ở [TRAINING_OVERVIEW.md](TRAINING_OVERVIEW.md), đối chiếu ngày 2026-12-17.

Hệ thống 5 Masked Double DQN agent (A, B, C, D, M) với Communication Bus in-memory, tích hợp SUMO/TraCI qua `Visualize/simulation/backend.py`.

## Cài đặt

```bash
pip install -r AI_Control_Traffic_Light/requirements.txt
# hoặc từ Visualize/
pip install -r Visualize/requirements.txt
```

## Train

```bash
# Từ repo root
python -m AI_Control_Traffic_Light.training.train_multi_agent \
  --mode cooperative \
  --episodes 100 \
  --scenario peak \
  --seed 42
```

Chế độ so sánh: `fixed`, `independent`, `cooperative`.

## Google Colab

Mở `AI_Control_Traffic_Light_Colab.ipynb` ở repo root và chạy từ trên xuống.
Ở cell nạp source, upload `AI_Control_Traffic_Light_Colab_source.zip` đi kèm.
Bundle chứa code hiện tại và các SUMO assets/catalog, không chứa model train sẵn.
Tạo lại bundle sau khi sửa code bằng:

```bash
python -m AI_Control_Traffic_Light.utils.package_colab_source
```

Nếu dùng Git, chọn commit đã chứa các sửa đổi Colab; notebook sẽ kiểm tra API
trước khi chạy. Không dùng các cell `%%writefile` từ notebook cũ vì chúng có thể
ghi đè các bản sửa backend/path hiện tại.

Notebook có thể ghi đè cấu hình trong cell. Kiểm tra các biến thời lượng và số episode của notebook trước khi chạy. CLI/YAML hiện tại dùng episode 420 giây, warm-up 120 giây, step train 0.1 giây và 1000 episode nếu không ghi đè số episode. Bắt đầu với bài kiểm tra ngắn phù hợp trước khi chạy dài.
`USE_DRIVE=True` lưu checkpoint sau từng episode; mỗi experiment có thư mục riêng.
Nếu dùng ổ đĩa Colab tạm, tải ZIP kết quả trước khi runtime kết thúc.

Trọng số NumPy nằm trong `.npz`; epsilon/cấu hình model nằm trong `.meta.json`.
File `.keras` chỉ là marker tương thích của implementation hiện tại.
Warm start nạp policy và epsilon, không khôi phục replay buffer/Adam state.

## Evaluate

```bash
python -m AI_Control_Traffic_Light.training.evaluate \
  --scenarios normal peak rain \
  --seeds 101 202 303 \
  --independent-models path/to/independent/models \
  --cooperative-models path/to/cooperative/models \
  --modes fixed actuated max_pressure independent cooperative
```

## Runtime (Live simulation)

1. Từ repo root, dùng `task sumo-ai` để khởi tạo ADAPTIVE với shared archive và checkpoint đã chọn.
2. Trong Dashboard, control mutations đi qua Spring `/api/control/**`. Ví dụ bên dưới là API Python trực tiếp dành cho chẩn đoán local:

```bash
curl -X POST http://localhost:9090/control-mode -H "Content-Type: application/json" \
  -d '{"mode":"ADAPTIVE"}'
```

3. Xem trạng thái agent:

```bash
curl http://localhost:9090/rl/status
```

Runtime loads checkpoints from `RL_MODELS_DIR`, or `AI_Control_Traffic_Light/models` by default.
Each agent needs matching `.npz` weights and `.meta.json` metadata. RL v2 requires
73 observation values, 2 actions, and `observation_version=rl-v2-link-pcu`.
The incompatible 41-input/4-action checkpoints from the feature branch are excluded.
Missing or incompatible models reject activation and retain the previous control mode.
A short validation checkpoint is not a trained or evaluated traffic policy.

Train and select a checkpoint from the repository root (PowerShell):

```powershell
python -m AI_Control_Traffic_Light.training.train_multi_agent --mode cooperative --episodes 100 --curriculum
$env:RL_MODELS_DIR = '<experiment output directory>/models'
# Start the SUMO runtime in this shell, then request ADAPTIVE mode.
```

Training uses seeded Poisson arrival clocks on the current `final` demand engine.
`demand_scale` scales only profile-minus-baseline demand; baseline ownership,
vehicle identities across retries, and lifecycle measurements remain intact.

## Kiến trúc

- **5 agent A, B, C, D, M** ↔ 5 giao lộ vật lý đã chọn trong bản đồ OSM
- **Actions:** 2 hành động rời rạc `KEEP_CURRENT_PHASE` (0) và `SWITCH_TO_NEXT_PHASE` (1) với action masking (`min_green_sec=10`, `max_green_sec=60`) và chuyển pha qua pha vàng
- **Reward:** delta stopped-PCU (local + global chia đều theo số nút) + phạt `SWITCH` + spillback dạng ramp trên tất cả corridor
