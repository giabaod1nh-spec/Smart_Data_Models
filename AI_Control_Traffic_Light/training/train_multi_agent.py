"""Train FedDQN / Centralized / Independent / Cooperative DQN with curriculum and PyTorch."""
import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import json
import logging
import math
from pathlib import Path
import time

from AI_Control_Traffic_Light.config.settings import load_rl_config
from AI_Control_Traffic_Light.environment.traffic_environment import TrafficEnvironment
from AI_Control_Traffic_Light.utils.seed import set_global_seed


def curriculum_stage(episode: int, episodes: int):
    fraction = (episode - 1) / max(1, episodes)
    if fraction < 0.25:
        return "normal", 1.0
    if fraction < 0.5:
        return "peak", 0.35
    if fraction < 0.75:
        return "peak", 1.0
    return ("rain" if episode % 2 else "incident"), 1.0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mode",
        choices=["independent", "cooperative", "centralized", "federated"],
        default="federated",
    )
    parser.add_argument("--episodes", type=int)
    parser.add_argument("--scenario", default="normal")
    parser.add_argument("--curriculum", action="store_true")
    parser.add_argument("--episode-seconds", type=float)
    parser.add_argument("--warmup-seconds", type=float)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--fed-sync-episodes", type=int)
    parser.add_argument("--fed-alpha", type=float)
    parser.add_argument("--fed-weight-mode", choices=["uniform", "positive_reward", "samples"])
    parser.add_argument("--fed-target-sync", choices=["hard", "polyak"])
    parser.add_argument("--fed-reset-optimizer", action="store_true")
    parser.add_argument("--fed-finetune-episodes", type=int)
    parser.add_argument("--use-neighbor-messages", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--warm-start", type=Path)
    parser.add_argument("--gui", action="store_true")
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args(argv)

    logging.basicConfig(level=args.log_level.upper())
    cfg = load_rl_config()
    cfg.training_mode = args.mode
    if args.mode == "cooperative" or args.use_neighbor_messages:
        cfg.use_neighbor_messages = True

    for argument, field_name in (
        ("episodes", "num_episodes"),
        ("seed", "seed"),
        ("episode_seconds", "episode_seconds"),
        ("warmup_seconds", "warmup_seconds"),
        ("fed_sync_episodes", "fed_sync_episodes"),
        ("fed_alpha", "fed_alpha"),
        ("fed_weight_mode", "fed_weight_mode"),
        ("fed_target_sync", "fed_target_sync"),
        ("fed_finetune_episodes", "fed_finetune_episodes"),
    ):
        value = getattr(args, argument)
        if value is not None:
            setattr(cfg, field_name, value)
    if args.fed_reset_optimizer:
        cfg.fed_reset_optimizer = True

    if cfg.num_episodes <= 0:
        raise ValueError("episodes must be positive")

    set_global_seed(cfg.seed)
    env = TrafficEnvironment(cfg, mode=args.mode, use_gui=args.gui)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output = args.output or cfg.models_dir / "experiments" / (timestamp + "-" + args.mode)
    output.mkdir(parents=True, exist_ok=True)
    (output / "experiment.json").write_text(
        json.dumps(dict(config=asdict(cfg), arguments=vars(args)), default=str, indent=2),
        encoding="utf-8",
    )

    total_rounds = max(1, math.ceil(cfg.num_episodes / max(1, cfg.fed_sync_episodes)))
    round_logs = []
    t_start = time.monotonic()

    try:
        if args.warm_start:
            env.manager.load_models(args.warm_start, strict=True)

        if args.mode == "federated" and env.manager.coordinator is not None:
            init_eps = env.manager.coordinator.compute_epsilon(1, total_rounds)
            env.manager.set_epsilon_all(init_eps)

        for ep in range(1, cfg.num_episodes + 1):
            seed = cfg.seed + ep
            set_global_seed(seed)
            scenario, scale = curriculum_stage(ep, cfg.num_episodes) if args.curriculum else (args.scenario, 1.0)
            metrics = env.run_episode(ep, scenario, train=True, seed=seed, demand_scale=scale)

            fed_summary = None
            if args.mode == "federated" and (ep % cfg.fed_sync_episodes == 0 or ep == cfg.num_episodes):
                completed_round = math.ceil(ep / cfg.fed_sync_episodes)
                fed_summary = env.manager.federated_round(completed_round + 1, total_rounds)
                fed_summary["episode"] = ep
                fed_summary["elapsed_wall_sec"] = round(time.monotonic() - t_start, 2)
                round_logs.append(fed_summary)
                (output / "federated_rounds.json").write_text(
                    json.dumps(round_logs, indent=2), encoding="utf-8"
                )

            env.manager.save_models(output / "models")
            payload = dict(
                seed=seed,
                scenario=scenario,
                demand_scale=scale,
                federated_round=fed_summary,
                **metrics.to_dict(),
            )
            (output / f"episode_{ep:04d}.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
            logging.info(
                "ep=%s/%s scenario=%s seed=%s reward=%.3f loss=%.5f queue=%.2f eps=%.3f",
                ep,
                cfg.num_episodes,
                scenario,
                seed,
                metrics.global_reward,
                metrics.avg_loss,
                metrics.avg_queue,
                env.manager.agents[env.node_ids[0]].epsilon,
            )

        # Optional local personalization fine-tuning after federated rounds
        if args.mode == "federated" and cfg.fed_finetune_episodes > 0:
            env.manager.set_learning_rate_all(cfg.learning_rate * 0.1)
            env.manager.set_epsilon_all(cfg.epsilon_min)
            for ft in range(1, cfg.fed_finetune_episodes + 1):
                ep = cfg.num_episodes + ft
                seed = cfg.seed + ep
                set_global_seed(seed)
                scenario, scale = ("rain" if ft % 2 else "peak"), 1.0
                metrics = env.run_episode(ep, scenario, train=True, seed=seed, demand_scale=scale)
                env.manager.save_models(output / "models_personalized")
                logging.info("finetune=%s/%s reward=%.3f queue=%.2f", ft, cfg.fed_finetune_episodes, metrics.global_reward, metrics.avg_queue)
    finally:
        env.close()

    print(f"Checkpoint directory: {output / 'models'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
