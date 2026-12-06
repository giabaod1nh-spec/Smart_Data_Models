"""Opt-in live controller + final measurement boundary acceptance."""
import os
import pytest

pytestmark = pytest.mark.skipif(os.getenv("RUN_SUMO_RL_INTEGRATION") != "1", reason="requires SUMO and localhost sockets")


def test_live_adaptive_activation_with_measurements(tmp_path, monkeypatch):
    from AI_Control_Traffic_Light.utils.path_setup import ensure_paths
    ensure_paths()
    from AI_Control_Traffic_Light.config.settings import load_rl_config
    from AI_Control_Traffic_Light.agents.agent_manager import AgentManager
    from simulation.backend import SumoBackend

    monkeypatch.setenv("RL_MODELS_DIR", str(tmp_path / "smoke-models"))
    config = load_rl_config()
    backend = SumoBackend(use_gui=False, seed=111, demand_seed=111,
        analytics_measurements=True, v1_observations=True, trip_metrics=True,
        behavior_experiment={"step_length": .1})
    try:
        backend.start()
        with pytest.raises(FileNotFoundError, match="RL_MODELS_DIR"):
            backend.set_control_mode("ADAPTIVE")
        assert backend.control_mode == "FIXED"
        assert backend.runtime.state.control_mode == "FIXED"
        assert all(not signal.manual_mode for signal in backend.signals.values())

        # Temporary untrained weights validate the runtime format and wiring only.
        AgentManager(config, trainable=False).save_models(config.models_dir)
        backend.set_control_mode("ADAPTIVE")
        assert backend.control_mode == "ADAPTIVE"
        assert backend._rl_controller.enabled
        for _ in range(300):
            assert backend.step()
        assert backend.simulation_time_sec == pytest.approx(30)
        assert len(backend._rl_controller.get_agent_status()) == 5
        assert "averageWaitingVehicles" in backend._rl_controller.get_global_metrics()
        assert backend.last_v1_cycle.success
        assert not backend.analytics.collection_errors
        for values in backend._traci.vehicle.getAllSubscriptionResults().values():
            assert backend.analytics.tc.VAR_LANE_ID in values
        backend.set_control_mode("FIXED")
        assert all(not signal.manual_mode for signal in backend.signals.values())
    finally:
        backend.stop()
    assert backend.analytics.source_complete
    assert not backend.analytics.collection_errors
