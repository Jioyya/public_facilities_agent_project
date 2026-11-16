"""Training and evaluation helpers for lightweight MARL policies."""
from typing import Dict

from trade_off.legacy_four_agent.marl.environment import FacilityNegotiationEnv
from trade_off.legacy_four_agent.marl.policies import IndependentQLearningPolicy, RuleBasedPolicy
from trade_off.legacy_four_agent.marl.reward import STAKEHOLDER_AGENTS


def train_marl(task_id: str, episodes: int = 200, policy_path: str = "trade_off/marl_policy.json") -> Dict:
    env = FacilityNegotiationEnv(task_id)
    policy = IndependentQLearningPolicy()
    episode_rewards = []
    for _ in range(episodes):
        state = env.reset()
        done = False
        total_reward = 0.0
        while not done:
            actions = {agent: policy.act(state, agent) for agent in STAKEHOLDER_AGENTS}
            next_state, reward_values, done, _info = env.step(actions)
            for agent, action in actions.items():
                policy.update(agent, state, action, reward_values[agent], next_state)
                total_reward += reward_values[agent]
            state = next_state
        episode_rewards.append(total_reward)
    policy.save(policy_path)
    return {
        "task_id": task_id,
        "episodes": episodes,
        "policy_path": policy_path,
        "avg_reward": sum(episode_rewards) / max(len(episode_rewards), 1),
        "last_reward": episode_rewards[-1] if episode_rewards else 0,
    }


def eval_marl(task_id: str, policy=None) -> Dict:
    env = FacilityNegotiationEnv(task_id)
    policy = policy or RuleBasedPolicy()
    state = env.reset()
    done = False
    history = []
    while not done:
        actions = {agent: policy.act(state, agent) for agent in STAKEHOLDER_AGENTS}
        state, reward_values, done, info = env.step(actions)
        history.append({"state": state, "rewards": reward_values, "actions": info["actions"]})
    return {"task_id": task_id, "rounds": len(history), "history": history, "final_state": state}
