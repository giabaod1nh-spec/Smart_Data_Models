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
    agent = DQNAgent("A",RLConfig(batch_size=1,target_tau=0),state_dim=3)
    agent.online.predict = lambda s: np.tile([5.,10.],(len(s),1))
    agent.target.predict = lambda s: np.tile([30.,2.],(len(s),1))
    captured = []
    agent.online.train_on_batch = lambda s,a,y: captured.extend(y) or 0.0
    agent.remember(np.zeros(3),0,1,np.zeros(3),terminal,next_mask=mask)
    agent.replay()
    assert captured[0] == pytest.approx(expected)
    for _ in range(10):
        assert agent.act(np.zeros(3),mask=[1,0]) == 0


def test_huber_backprop_matches_finite_difference():
    np.random.seed(9)
    net = MLPNetwork(3,2,[4],0.001)
    states = np.array([[.2,.4,.6],[.3,.7,.8]],dtype=np.float32)
    actions = np.array([0,1]); targets = np.array([.5,5.])
    def loss():
        d = net.predict(states)[np.arange(2),actions]-targets
        return np.mean(np.where(abs(d)<=1,0.5*d*d,abs(d)-0.5))
    numeric = []
    for w in net.weights:
        grad = np.zeros_like(w)
        for index in np.ndindex(w.shape):
            original = w[index]
            w[index] = original + .001; hi = loss()
            w[index] = original - .001; lo = loss()
            w[index] = original
            grad[index] = (hi-lo)/.002
        numeric.append(grad)
    net.train_on_batch(states,actions,targets)
    for expected, moment in zip(numeric,net.m_w):
        np.testing.assert_allclose(moment/.1,expected,atol=2e-4,rtol=.01)


def test_checkpoint_rejects_old_or_missing_metadata(tmp_path):
    a = DQNAgent("A",RLConfig())
    path = tmp_path/"agent_A.keras"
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
    assert sb.local_vector(snap(100))[6] > sb.local_vector(snap(50))[6]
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
