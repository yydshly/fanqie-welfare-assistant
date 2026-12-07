from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


BROWSE_TASK = "浏览商品赚钱"
BROWSE_SECONDS = 60
READING_CHALLENGE_SECONDS = 70
CAR_BROWSE_SECONDS = 15
LUNCH_REWARD = 160
MEAL_STREAK_DAY2_REWARD = 154
RED_DIRECT_LIMIT = 5


class TaskMode(str, Enum):
    DIRECT = "直领"
    ROUNDS = "按轮领取"
    WINDOW = "按时段领取"
    DETAIL = "详情复查"
    PROCEDURE = "完成后发放"
    PREPARATION = "预约或计时"
    MEDIA = "观看"
    READING = "阅读或听书"
    ACTIVITY = "活动交互"
    EXCLUDED = "已排除"
    REVIEW = "需验证"


class Evidence(str, Enum):
    DIRECT = "direct"
    ENTRY = "entry"
    WAITING = "waiting"
    VIDEO = "video"
    DONE = "done"


@dataclass(frozen=True)
class TaskRule:
    mode: TaskMode
    priority: int
    evidence: Evidence
    quick_select: bool = False
    probe_detail: bool = False


@dataclass(frozen=True)
class TaskStep:
    task_id: str
    title: str
    expected_coins: int | None
    round_completed: int | None = None
    meal_reward: str | None = None

    @property
    def estimated_seconds(self) -> int | None:
        return task_duration(self.task_id, self.expected_coins)

    @property
    def opportunity(self) -> tuple[str, str | int | None]:
        if self.meal_reward:
            return "吃饭补贴", self.meal_reward
        if self.round_completed is not None:
            return self.task_id, self.round_completed
        return self.task_id, self.expected_coins


def task_duration(task_id: str, expected_coins: int | None) -> int | None:
    if task_id == "读书挑战赛" and expected_coins is None:
        return READING_CHALLENGE_SECONDS
    return {BROWSE_TASK: BROWSE_SECONDS, "车主每日领金币": CAR_BROWSE_SECONDS}.get(task_id)


_CHEST = TaskRule(TaskMode.DIRECT, 10, Evidence.DIRECT, quick_select=True)
_DIRECT = TaskRule(TaskMode.DIRECT, 30, Evidence.DIRECT, quick_select=True)
_DETAIL = TaskRule(TaskMode.DETAIL, 40, Evidence.ENTRY)
_PROCEDURE = TaskRule(TaskMode.PROCEDURE, 50, Evidence.ENTRY)

TASK_RULES = {
    "顶部存钱罐": _CHEST,
    "悬浮宝箱": _CHEST,
    "签到领金币": TaskRule(TaskMode.DIRECT, 30, Evidence.DIRECT, quick_select=True, probe_detail=True),
    "老用户7天回归礼": _DIRECT,
    "读书挑战赛": TaskRule(TaskMode.DIRECT, 30, Evidence.DIRECT, quick_select=True, probe_detail=True),
    "阅读看剧奖励": _DIRECT,
    "喝水赚金币": TaskRule(TaskMode.DIRECT, 20, Evidence.DIRECT, quick_select=True),
    "红包10连开": TaskRule(TaskMode.ROUNDS, 35, Evidence.DIRECT, quick_select=True),
    "每天定时领奖": TaskRule(TaskMode.WINDOW, 0, Evidence.ENTRY),
    "抽奖必中金币": _DETAIL,
    "吃饭补贴": _DETAIL,
    "吃饭补贴升级": _DETAIL,
    BROWSE_TASK: _PROCEDURE,
    "车主每日领金币": _PROCEDURE,
    "金币红包雨": TaskRule(TaskMode.ACTIVITY, 70, Evidence.ENTRY),
    "预约领金币": TaskRule(TaskMode.DIRECT, 5, Evidence.DIRECT, quick_select=True, probe_detail=True),
    "睡觉赚金币": TaskRule(TaskMode.DIRECT, 20, Evidence.DIRECT, quick_select=True, probe_detail=True),
}

OBSERVED_TASK_MODES = {
    "睡觉赚金币": TaskMode.PREPARATION,
    "看视频赚金币": TaskMode.MEDIA,
    "连续刷视频领金币": TaskMode.MEDIA,
    "看直播赚超大额金币": TaskMode.MEDIA,
    "读出版物赚金币": TaskMode.READING,
    "读短篇赚金币": TaskMode.READING,
    "边听边读赚金币": TaskMode.READING,
    "听书赚金币": TaskMode.READING,
    "逛街赚金币": TaskMode.PROCEDURE,
    "跳一跳赢金币": TaskMode.ACTIVITY,
    "翻卡赢金币": TaskMode.ACTIVITY,
    "戳泡泡领金币": TaskMode.ACTIVITY,
    "玩游戏赚大额金币": TaskMode.ACTIVITY,
}

NO_REWARD_OUTCOMES = frozenset({
    "already_claimed", "already_booked", "booked", "zero_reward", "cooldown", "accumulating", "video_required", "next_window",
    "condition_unconfirmed", "condition_changed",
})
CONTINUABLE_OUTCOMES = NO_REWARD_OUTCOMES | {"verified"}


def task_steps(
    task_id: str, title: str, expected_coins: int | None, completed_rounds: int | None,
) -> tuple[TaskStep, ...]:
    if TASK_RULES[task_id].mode == TaskMode.ROUNDS:
        if completed_rounds is None or not 0 <= completed_rounds < RED_DIRECT_LIMIT:
            raise ValueError("当前红包轮次未确认。")
        return tuple(
            TaskStep(task_id, f"{title}第{completed + 1}轮", 400, round_completed=completed)
            for completed in range(completed_rounds, RED_DIRECT_LIMIT)
        )
    if task_id in {"吃饭补贴", "吃饭补贴升级"}:
        second_day = TaskStep(task_id, "连续吃饭第2天奖励", MEAL_STREAK_DAY2_REWARD, meal_reward="连续吃饭第2天奖励")
        if expected_coins == LUNCH_REWARD:
            return (TaskStep(task_id, "午饭补贴", LUNCH_REWARD, meal_reward="午饭补贴"), second_day)
        if expected_coins == MEAL_STREAK_DAY2_REWARD:
            return (second_day,)
        return (
            TaskStep(task_id, "晚饭补贴", 79, meal_reward="晚饭补贴"),
            TaskStep(task_id, "连续吃饭首日奖励", 35, meal_reward="连续吃饭首日奖励"),
        )
    return (TaskStep(task_id, title, expected_coins),)
