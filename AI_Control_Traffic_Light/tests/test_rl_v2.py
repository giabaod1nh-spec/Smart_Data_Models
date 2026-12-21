from types import SimpleNamespace
import json
import numpy as np
import pytest

from AI_Control_Traffic_Light.agents.dqn_agent import DQNAgent, MLPNetwork
from AI_Control_Traffic_Light.config.settings import RLConfig
from AI_Control_Traffic_Light.environment.action_executor import ActionExecutor
from AI_Control_Traffic_Light.environment.reward_calculator import RewardCalculator
from AI_Control_Traffic_Light.environment.state_builder import StateBuilder
from AI_Control_Traffic_Light.environment.topology import CORRIDORS, NEIGHBOR_GRAPH


@pytest.mark.parametrize("elapsed,pending,phase,expected", [
    (0,False,"NS_GREEN",[1,0]), (10,False,"NS_GREEN",[1,1]),
    (60,False,"NS_GREEN",[0,1]), (60,True,"NS_YELLOW",[1,0])])
def test_green_masks(elapsed,pending,phase,expected):
    sc = SimpleNamespace(transition_pending=pending, current_phase_name=lambda t:phase,
                         phase_elapsed_seconds=lambda t:elapsed)
    np.testing.assert_array_equal(ActionExecutor().action_mask(sc,None),expected)


def test_switch_targets_green_not_yellow():
    targets = []
    sc = SimpleNamespace(transition_pending=False, current_phase_name=lambda t:"NS_GREEN",
        phase_elapsed_seconds=lambda t:15, force_phase=lambda t,p:targets.append(p),
        apply_manual_hold=lambda t:None)
    ActionExecutor().apply("A",1,sc,None)
    assert targets == ["EW_GREEN"]


@pytest.mark.parametrize("mask,terminal,expected", [([1,0],False,1+0.95*30),
    ([1,1],False,1+0.95*2), ([1,1],True,1)])
def test_double_dqn_masked_bootstrap(mask,terminal,expected):
    import torch
    agent = DQNAgent("A",RLConfig(batch_size=1,target_tau=0,gamma=0.95,device="cpu"),state_dim=3)
    agent.q_net.forward = lambda s: torch.tensor([[5.,10.]] * len(s), dtype=torch.float32, requires_grad=True)
    agent.target_net.forward = lambda s: torch.tensor([[30.,2.]] * len(s), dtype=torch.float32)
    captured = []
    orig_loss = agent.loss_fn
    def spy_loss(pred, target):
        captured.extend(target.detach().cpu().numpy().tolist())
        return orig_loss(pred, target)
    agent.loss_fn = spy_loss
    agent.remember(np.zeros(3),0,1,np.zeros(3),terminal,next_mask=mask)
    agent.replay()
    assert captured[0] == pytest.approx(expected, rel=1e-5)
    for _ in range(10):
        assert agent.act(np.zeros(3),mask=[1,0]) == 0


def test_huber_loss_finite_and_updates_weights():
    import torch
    torch.manual_seed(9)
    agent = DQNAgent("A", RLConfig(batch_size=2, learning_rate=0.01, grad_clip_norm=1.0, device="cpu"), state_dim=3)
    before = {k: v.clone() for k, v in agent.q_net.state_dict().items()}
    for i in range(4):
        s = np.array([0.2, 0.4, 0.6], dtype=np.float32) * (i + 1)
        agent.remember(s, i % 2, 1.5, s, done=False, next_mask=[1, 1])
    loss = agent.replay()
    assert loss is not None and np.isfinite(loss)
    after = agent.q_net.state_dict()
    assert any(not torch.equal(before[k], after[k]) for k in before)


def test_checkpoint_rejects_old_or_missing_metadata(tmp_path):
    a = DQNAgent("A",RLConfig(device="cpu"))
    path = tmp_path/"agent_A.pt"
    with pytest.raises(FileNotFoundError): a.load(path)
    a.save(path)
    meta = path.with_suffix(".meta.json")
    data = json.loads(meta.read_text()); data["action_size"] = 4
    meta.write_text(json.dumps(data))
    with pytest.raises(ValueError,match="action_size"): a.load(path)


def test_reward_delta_scale_and_queue_information():
    cfg=RLConfig(); reward=RewardCalculator(cfg); sb=StateBuilder(cfg)
    snap=lambda q:{"directions":{"East":{"stopped_pcu":q,"queue_length_vehicles":q}}}
    assert reward.local_reward("A",snap(100)) == 0
    assert reward.local_reward("A",snap(50)) == pytest.approx(1)
    assert sb.local_vector(snap(100))[8] > sb.local_vector(snap(50))[8]
    assert set(NEIGHBOR_GRAPH["M"]) == {"A","B","C","D"}
    assert CORRIDORS


def test_neighbor_last_action_and_missing_flags():
    from AI_Control_Traffic_Light.communication.message import AgentMessage
    sb=StateBuilder(RLConfig())
    msg=AgentMessage("A",0,prev_action=1)
    block=sb.neighbor_block(msg)
    assert block.shape == (14,)
    np.testing.assert_array_equal(block[9:11],[0,1])
    np.testing.assert_array_equal(sb.neighbor_block(None,has_neighbor=True)[11:13],[1,0])


def test_config_step_length_and_manager_reset():
    from AI_Control_Traffic_Light.config.settings import load_rl_config
    from AI_Control_Traffic_Light.agents.agent_manager import AgentManager
    cfg = load_rl_config()
    assert cfg.sumo_step_length == pytest.approx(0.1)
    mgr = AgentManager(cfg, node_ids=["A"])
    mgr._last_global_reward = 2.5
    mgr._last_local_rewards["A"] = 1.0
    mgr.action_exec._last_actions["A"] = 1
    mgr.reset_episode()
    assert mgr._last_global_reward == 0.0
    assert mgr._last_local_rewards == {}
    assert mgr.action_exec.last_action("A") == 0
