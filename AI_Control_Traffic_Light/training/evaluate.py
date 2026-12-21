"""Evaluate trained FedDQN / Centralized / Independent / Cooperative policies and baselines."""
import argparse
import csv
import json
from pathlib import Path
import statistics

from AI_Control_Traffic_Light.agents.agent_manager import AgentManager
from AI_Control_Traffic_Light.config.settings import load_rl_config
from AI_Control_Traffic_Light.environment.traffic_environment import MODES, TrafficEnvironment
from AI_Control_Traffic_Light.utils.seed import set_global_seed


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--scenarios", nargs="+", default=["normal", "peak", "rain"])
    p.add_argument("--seeds", nargs="+", type=int, default=[101, 202, 303])
    p.add_argument("--modes", nargs="+", choices=MODES, default=["fixed", "independent", "centralized", "federated"])
    p.add_argument("--independent-models", type=Path)
    p.add_argument("--cooperative-models", type=Path)
    p.add_argument("--centralized-models", type=Path)
    p.add_argument("--federated-models", type=Path)
    p.add_argument("--use-neighbor-messages", action="store_true")
    p.add_argument("--episode-seconds", type=float, default=900)
    p.add_argument("--warmup-seconds", type=float, default=180)
    p.add_argument("--output", type=Path, default=Path("rl-evaluation"))
    args = p.parse_args(argv)

    model_dirs = {
        "independent": args.independent_models,
        "cooperative": args.cooperative_models,
        "centralized": args.centralized_models,
        "federated": args.federated_models,
    }

    # Preflight all requested policies before starting expensive SUMO runs.
    for mode in args.modes:
        if mode in model_dirs:
            if model_dirs[mode] is None:
                p.error(f"--{mode}-models is required to evaluate a trained policy")
            cfg_check = load_rl_config()
            if mode == "cooperative" or args.use_neighbor_messages:
                cfg_check.use_neighbor_messages = True
            AgentManager(
                cfg_check,
                cooperative=mode == "cooperative" or (mode == "federated" and cfg_check.use_neighbor_messages),
                trainable=False,
                federated=mode == "federated",
                centralized=mode == "centralized",
            ).load_models(model_dirs[mode], strict=True)

    args.output.mkdir(parents=True, exist_ok=True)
    rows = []
    for scenario in args.scenarios:
        for seed in args.seeds:
            for mode in args.modes:
                cfg = load_rl_config()
                if mode == "cooperative" or args.use_neighbor_messages:
                    cfg.use_neighbor_messages = True
                set_global_seed(seed)
                env = TrafficEnvironment(
                    cfg,
                    mode=mode,
                    max_sim_time_sec=args.episode_seconds,
                    warmup_seconds=args.warmup_seconds,
                )
                try:
                    if mode in model_dirs:
                        env.manager.load_models(model_dirs[mode], strict=True)
                    metrics = env.run_episode(0, scenario, train=False, seed=seed)
                    full = dict(mode=mode, scenario=scenario, seed=seed, **metrics.to_dict())
                    (args.output / f"{mode}-{scenario}-{seed}.json").write_text(
                        json.dumps(full, indent=2), encoding="utf-8"
                    )
                    rows.append({k: v for k, v in full.items() if isinstance(v, (str, int, float))})
                finally:
                    env.close()

    with (args.output / "episodes.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    summary = []
    for scenario in args.scenarios:
        for mode in args.modes:
            group = [r for r in rows if r["scenario"] == scenario and r["mode"] == mode]
            entry = dict(mode=mode, scenario=scenario, seeds=len(group))
            for metric in (
                "avg_loss",
                "avg_q_mean",
                "global_reward",
                "avg_queue",
                "avg_waiting",
                "throughput",
                "total_waiting_vehicle_seconds",
                "avg_completed_travel_time_sec",
                "demand_pending",
                "sumo_pending",
            ):
                values = [r[metric] for r in group]
                entry[metric] = dict(
                    mean=statistics.mean(values),
                    std=statistics.stdev(values) if len(values) > 1 else 0.0,
                )
            summary.append(entry)
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
