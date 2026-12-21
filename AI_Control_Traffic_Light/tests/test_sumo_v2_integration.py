"""Opt-in acceptance using a real SUMO process and localhost TraCI socket."""
import os
import numpy as np
import pytest

pytestmark = pytest.mark.skipif(os.getenv("RUN_SUMO_RL_INTEGRATION") != "1", reason="requires SUMO and localhost sockets")


@pytest.mark.parametrize("mode",["fixed","actuated","max_pressure","independent","cooperative","centralized","federated"])
def test_real_sumo_modes(mode,tmp_path):
    from AI_Control_Traffic_Light.config.settings import RLConfig
    from AI_Control_Traffic_Light.environment.traffic_environment import TrafficEnvironment
    cfg=RLConfig(batch_size=4,memory_size=100,use_neighbor_messages=(mode=="cooperative"))
    env=TrafficEnvironment(cfg,mode=mode,max_sim_time_sec=120,warmup_seconds=20)
    try:
        result=env.run_episode(1,"normal",seed=101,train=True)
        assert result.steps >= 20
        assert np.isfinite(result.global_reward)
        if mode in ("independent","cooperative","centralized","federated"):
            for agent in env.manager.agents.values():
                assert agent.update_count > 0
                assert agent.memory[-1][4] is False  # time-limit truncation bootstraps
                assert np.isfinite(agent.last_loss)
            env.manager.save_models(tmp_path)
            env.manager.load_models(tmp_path,strict=True)
        print(mode,result.to_dict())
    finally:
        env.close()
