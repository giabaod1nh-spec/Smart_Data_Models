"""Train RL v2 with seeded episodes, warm-up and an optional demand curriculum."""
import argparse
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from dataclasses import asdict
from AI_Control_Traffic_Light.config.settings import load_rl_config
from AI_Control_Traffic_Light.environment.traffic_environment import TrafficEnvironment
from AI_Control_Traffic_Light.utils.seed import set_global_seed

def curriculum_stage(episode, episodes):
    fraction = (episode - 1) / max(1, episodes)
    if fraction < 0.25:
        return "normal", 1.0
    if fraction < 0.5:
        return "peak", 0.35
    if fraction < 0.75:
        return "peak", 1.0
    return ("rain" if episode % 2 else "incident"), 1.0

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["independent", "cooperative"], default="independent")
    parser.add_argument("--episodes", type=int)
    parser.add_argument("--scenario", default="normal")
    parser.add_argument("--curriculum", action="store_true")
    parser.add_argument("--episode-seconds", type=float)
    parser.add_argument("--warmup-seconds", type=float)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--warm-start", type=Path)
    parser.add_argument("--gui", action="store_true")
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args(argv)
    logging.basicConfig(level=args.log_level.upper())
    cfg = load_rl_config()
    for argument, field in (("episodes","num_episodes"), ("seed","seed"),
                            ("episode_seconds","episode_seconds"), ("warmup_seconds","warmup_seconds")):
        value = getattr(args, argument)
        if value is not None:
            setattr(cfg, field, value)
    if cfg.num_episodes <= 0:
        raise ValueError("episodes must be positive")
    set_global_seed(cfg.seed)
    env = TrafficEnvironment(cfg, mode=args.mode, use_gui=args.gui)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output = args.output or cfg.models_dir / "experiments" / (timestamp + "-" + args.mode)
    output.mkdir(parents=True, exist_ok=True)
    (output / "experiment.json").write_text(json.dumps(dict(config=asdict(cfg), arguments=vars(args)), default=str, indent=2))
    try:
        if args.warm_start:
            env.manager.load_models(args.warm_start, strict=True)
        for ep in range(1, cfg.num_episodes + 1):
            seed = cfg.seed + ep
            set_global_seed(seed)
            scenario, scale = curriculum_stage(ep,cfg.num_episodes) if args.curriculum else (args.scenario,1.0)
            # Disturbance stage retains peak demand; rain itself does not change it.
            metrics = env.run_episode(ep, scenario, train=True, seed=seed, demand_scale=scale)
            env.manager.save_models(output / "models")
            payload = dict(seed=seed, scenario=scenario, demand_scale=scale, **metrics.to_dict())
            (output / f"episode_{ep:04d}.json").write_text(json.dumps(payload,indent=2))
            logging.info("ep=%s scenario=%s seed=%s reward=%.3f queue=%.2f loss=%s",
                         ep,scenario,seed,metrics.global_reward,metrics.avg_queue,metrics.agent_diagnostics)
    finally:
        env.close()
    print(f"Checkpoint directory: {output / 'models'}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
