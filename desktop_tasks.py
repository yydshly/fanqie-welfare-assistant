from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import Enum
from itertools import count
import json
from pathlib import Path
from typing import Callable
from uuid import uuid4

from coin_claim import ClaimError, Device
from fanqie_tasks import fanqie_session, pending_path
from task_rules import (
    CONTINUABLE_OUTCOMES, OBSERVED_TASK_MODES, RED_DIRECT_LIMIT, TASK_RULES,
    Evidence, TaskMode, TaskStep, task_duration, task_steps,
)


class TaskStatus(str, Enum):
    READY = "可执行"
    ACTION = "需做任务"
    PREPARE = "可预约"
    DETAIL = "详情复查"
    WINDOW = "时段复查"
    WAITING = "等条件"
    VIDEO = "需视频"
    DONE = "已完成"
    REVIEW = "待确认"
    UNSUPPORTED = "待适配"
    EXCLUDED = "已跳过"
    UNSEEN = "本次未识别"


class TaskGroup(str, Enum):
    DIRECT = "可直领"
    TIMED = "需耗时"
    ACTION = "其他可执行"
    WAITING = "本轮不执行"


ELIGIBLE_STATUS = {
    TaskMode.DIRECT: TaskStatus.READY,
    TaskMode.ROUNDS: TaskStatus.READY,
    TaskMode.WINDOW: TaskStatus.WINDOW,
    TaskMode.DETAIL: TaskStatus.DETAIL,
    TaskMode.PROCEDURE: TaskStatus.ACTION,
    TaskMode.ACTIVITY: TaskStatus.ACTION,
    TaskMode.PREPARATION: TaskStatus.PREPARE,
}


@dataclass(frozen=True)
class TaskRow:
    task_id: str
    title: str
    status: TaskStatus
    detail: str
    expected_coins: int | None = None
    mode: TaskMode = TaskMode.REVIEW
    completed_rounds: int | None = None
    visible: bool = True

    @property
    def selectable(self) -> bool:
        rule = TASK_RULES.get(self.task_id)
        return bool(rule and rule.mode == self.mode and (
            self.status == ELIGIBLE_STATUS[rule.mode] or (rule.probe_detail and self.status == TaskStatus.DETAIL)
        ))

    @property
    def estimated_seconds(self) -> int | None:
        return task_duration(self.task_id, self.expected_coins) if self.selectable else None

    @property
    def group(self) -> TaskGroup:
        if self.selectable and self.status == TaskStatus.READY:
            return TaskGroup.DIRECT
        if self.estimated_seconds is not None:
            return TaskGroup.TIMED
        return TaskGroup.ACTION if self.selectable else TaskGroup.WAITING

    @property
    def action_label(self) -> str:
        if not self.selectable:
            return "—"
        if self.estimated_seconds is not None:
            action = "阅读" if self.task_id == "读书挑战赛" else "浏览"
            return f"{action}约 {self.estimated_seconds} 秒"
        if self.status == TaskStatus.DETAIL:
            return "预约次日" if self.task_id == "预约领金币" else "复查详情"
        return self.mode.value


@dataclass(frozen=True)
class ScanSnapshot:
    device_serial: str
    identity: str
    rows: tuple[TaskRow, ...]
    scanned_at: str
    reached_footer: bool
    pending_count: int

    @property
    def ready_ids(self) -> tuple[str, ...]:
        return tuple(
            row.task_id for row in self.rows
            if row.selectable and row.status == TaskStatus.READY and TASK_RULES[row.task_id].quick_select
        )

    @property
    def selectable_ids(self) -> tuple[str, ...]:
        return tuple(row.task_id for row in self.rows if row.selectable)

    def plan(self, selected: set[str]) -> tuple[TaskRow, ...]:
        if self.pending_count:
            raise ClaimError("设备有待核账记录，请先重新核账。")
        if not selected:
            raise ClaimError("请先勾选可执行任务。")
        if not selected.issubset(self.selectable_ids):
            raise ClaimError("选中的任务包含不可执行项，请重新扫描。")
        selected_rows = (row for row in self.rows if row.task_id in selected)
        return tuple(sorted(selected_rows, key=lambda row: (row.estimated_seconds is not None,
                                                            TASK_RULES[row.task_id].priority)))


@dataclass(frozen=True)
class ExecutionProgress:
    phase: str
    round_number: int = 0
    step: TaskStep | None = None
    processed: int = 0
    total: int | None = None
    confirmed_coins: int = 0
    pending_count: int = 0
    latest_result: str = ""
    snapshot: ScanSnapshot | None = None


def classify_task(item: dict) -> TaskRow:
    name = item["task"]
    coverage = item.get("coverage")
    observed = item.get("observed_state", "")
    condition = item.get("execution_note") or item.get("remaining_execution")
    detail = observed or condition or item["type"]
    evidence = item.get("evidence")
    rule = TASK_RULES.get(name)
    mode = rule.mode if rule else OBSERVED_TASK_MODES.get(name, TaskMode.REVIEW)
    rounds = item.get("completed_rounds")
    amount = item.get("expected_coins")
    if coverage == "excluded":
        mode = TaskMode.EXCLUDED
    elif evidence == Evidence.VIDEO:
        mode = TaskMode.MEDIA
    if not item.get("visible_now", True):
        return TaskRow(name, name, TaskStatus.UNSEEN, detail, mode=mode, visible=False)

    if mode == TaskMode.EXCLUDED:
        status = TaskStatus.EXCLUDED
    elif coverage == "observed_done" or evidence == Evidence.DONE:
        status = TaskStatus.DONE
    elif mode == TaskMode.MEDIA:
        status = TaskStatus.VIDEO
    elif evidence == Evidence.WAITING:
        status = TaskStatus.WAITING
        detail = {"cooldown": "宝箱冷却中", "accumulating": "正在积攒金币"}.get(observed, detail)
    elif coverage == "mapped" and rule and evidence == rule.evidence:
        valid_amount = rule.evidence != Evidence.DIRECT or (type(amount) is int and amount > 0)
        valid_round = mode != TaskMode.ROUNDS or (type(rounds) is int and 0 <= rounds < RED_DIRECT_LIMIT)
        status = ELIGIBLE_STATUS[mode] if valid_amount and valid_round else TaskStatus.REVIEW
    elif coverage == "mapped" and rule and rule.probe_detail and evidence == Evidence.ENTRY:
        status = TaskStatus.DETAIL
    elif coverage == "unmapped":
        status = TaskStatus.UNSUPPORTED
    else:
        status = TaskStatus.REVIEW
    if status in {TaskStatus.WAITING, TaskStatus.VIDEO, TaskStatus.REVIEW, TaskStatus.UNSUPPORTED}:
        if condition and condition.rstrip("。") not in detail.rstrip("。"):
            detail = f"{detail.rstrip('。')}。{condition}"
    return TaskRow(name, name, status, detail, amount, mode, rounds)


RESULT_LABELS = {
    "verified": "已到账",
    "unverified": "待核账",
    "pending_receipt": "待核账",
    "not_attempted": "未执行",
    "error": "执行中断",
    "condition_changed": "条件已变化",
    "condition_unconfirmed": "条件未确认",
    "already_claimed": "已领取",
    "already_booked": "已预约",
    "booked": "已预约",
    "cooldown": "冷却中",
    "accumulating": "积攒中",
    "video_required": "需视频",
    "next_window": "等待下一时段",
    "zero_reward": "本次无奖励",
}


@dataclass
class TaskResult:
    task: str
    status: str
    coins: int | None = None
    detail: str = ""
    previous: bool = False
    step_index: int | None = None

    @classmethod
    def from_outcome(cls, task: str, outcome: dict, expected_coins: int | None = None) -> TaskResult:
        status = outcome["status"]
        before = outcome.get("before", {}).get("balance")
        after = outcome.get("after", {}).get("balance")
        coins = None
        detail = outcome.get("message") or outcome.get("detail") or outcome.get("reason") or ""
        if status == "verified":
            delta = after - before if type(before) is int and type(after) is int else 0
            if delta > 0 and (expected_coins is None or delta == expected_coins):
                coins = delta
                detail = f"官方金币收益 {before} → {after}"
            else:
                status = "unverified"
                detail = "领取回传与本项金币档位或官方余额变化不一致"
        if not detail:
            detail = {
                "condition_unconfirmed": "当前页面或领取条件无法确认",
                "condition_changed": "领取前复查时，任务状态已改变",
                "unverified": "领取结果与官方明细正在等待核对",
            }.get(status, outcome.get("reward_state", ""))
        return cls(task=task, status=status, coins=coins, detail=detail)


def local_date() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


@dataclass
class RunRecord:
    run_id: str
    started_at: str
    kind: str
    device_label: str
    planned_tasks: tuple[str, ...] = ()
    results: list[TaskResult] = field(default_factory=list)
    pending_count: int = 0
    ended_at: str | None = None
    message: str = ""
    scans: int = 0
    scan_complete: bool = False
    active_step: str = ""
    status: str = ""
    task_summary: list[TaskResult] = field(default_factory=list)
    device_identity: str = ""
    plan_steps: list[TaskStep] = field(default_factory=list)
    cursor: int = 0
    round_start: int = 0

    @property
    def confirmed_coins(self) -> int:
        return sum(result.coins or 0 for result in self.results if result.status == "verified" and not result.previous)

    @property
    def resumable(self) -> bool:
        return bool(
            self.device_identity and self.status in {"running", "paused", "stopped"}
            and (self.cursor < len(self.plan_steps) or self.pending_count
                 or (self.kind == "整页自动" and (self.scans or self.plan_steps))
                 or self.status == "running")
        )

    @property
    def next_step_title(self) -> str:
        if self.active_step:
            return self.active_step
        if self.cursor < len(self.plan_steps):
            return self.plan_steps[self.cursor].title
        return "复扫福利页" if self.kind == "整页自动" else "核对领取结果"

    def set_step_result(self, index: int, result: TaskResult) -> None:
        result.step_index = index
        for offset, item in enumerate(self.results):
            if item.step_index == index:
                self.results[offset] = result
                return
        self.results.append(result)


class RunHistory:
    def __init__(self, directory: Path | None = None):
        self.directory = directory if directory is not None else pending_path("desktop").parent.parent / "desktop" / "runs"

    def save(self, run: RunRecord) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        target = self.directory / f"{run.run_id}.json"
        temp = target.with_suffix(".tmp")
        temp.write_text(json.dumps(asdict(run), ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(target)

    def load(self) -> list[RunRecord]:
        runs = []
        for item in self.directory.glob("*.json"):
            try:
                record = json.loads(item.read_text(encoding="utf-8"))
                record["results"] = [TaskResult(**row) for row in record["results"]]
                record["task_summary"] = [TaskResult(**row) for row in record.get("task_summary", [])]
                record["plan_steps"] = [TaskStep(**step) for step in record.get("plan_steps", [])]
                runs.append(RunRecord(**record))
            except (OSError, KeyError, TypeError, ValueError) as error:
                raise ClaimError(f"无法读取本地运行记录 {item.name}。") from error
        return sorted(runs, key=lambda run: run.started_at, reverse=True)


class DesktopTasks:
    def __init__(self, adb: str, history: RunHistory | None = None):
        self.adb = adb
        self.history = history or RunHistory()

    def session(self, serial: str):
        return fanqie_session(Device(self.adb, serial))

    def scan(self, serial: str) -> ScanSnapshot:
        with self.session(serial) as fanqie:
            fanqie.open_welfare()
            return self._snapshot(serial, fanqie)

    def _snapshot(self, serial: str, fanqie) -> ScanSnapshot:
        report = fanqie.coverage_report()
        if report["status"] == "unrecognized_layout":
            raise ClaimError("已扫到页底，但未识别到番茄任务卡片，请核对版本与页面。")
        rows = tuple(classify_task(row) for row in report["known_tasks"] if row["coverage"] != "group")
        return ScanSnapshot(
            serial, fanqie.identity, rows, local_date(), report["reached_footer"], len(fanqie.journal.entries)
        )

    def execute(
        self, snapshot: ScanSnapshot, selected: set[str], device_label: str,
        should_stop: Callable[[], bool], progress: Callable[[str], None],
        *, on_update: Callable[[ExecutionProgress], None] | None = None,
    ) -> RunRecord:
        plan = snapshot.plan(selected)
        steps = [step for row in plan for step in self._steps(row)]
        run = RunRecord(uuid4().hex, local_date(), "领取", device_label, tuple(step.title for step in steps),
                        status="running", plan_steps=steps)
        self.history.save(run)
        publish = self._progress_publisher(run, on_update)
        publish("准备执行", total=len(steps))
        try:
            with self.session(snapshot.device_serial) as fanqie:
                if fanqie.identity != snapshot.identity:
                    raise ClaimError("当前设备与扫描结果不一致，请重新扫描。")
                self._bind_run(fanqie, run)
                if self._recover_receipts(fanqie, run, publish):
                    fanqie.prepare_recovery()
                    self._execute_plan(fanqie, run, should_stop, progress, publish)
                    if run.status == "running":
                        run.status, run.message = "complete", "已处理本次选中的任务。"
        except (ClaimError, OSError, ValueError) as error:
            run.status, run.message = "paused", str(error)
        return self._finish_run(run)

    def _bind_run(self, fanqie, run: RunRecord) -> None:
        if any(item.resumable and item.device_identity == fanqie.identity for item in self.history.load()):
            raise ClaimError("这台手机有尚未完成的运行，请点击「继续上次执行」。")
        run.device_identity = fanqie.identity
        self.history.save(run)

    def _finish_run(self, run: RunRecord) -> RunRecord:
        if run.status in {"paused", "stopped"} and run.kind == "领取":
            existing = {result.step_index for result in run.results}
            for index in range(run.cursor, len(run.plan_steps)):
                if index not in existing:
                    run.set_step_result(index, TaskResult(run.plan_steps[index].title, "not_attempted", detail=run.message))
        if run.status != "complete" and run.kind == "整页自动":
            eligible = set(ELIGIBLE_STATUS.values())
            for row in run.task_summary:
                note = f"。尚有步骤未下发：{run.message}"
                if row.status in eligible and note not in row.detail:
                    row.detail += note
        run.ended_at = local_date()
        self.history.save(run)
        return run

    def _execute_plan(self, fanqie, run, should_stop, progress, publish, *, automatic=False) -> None:
        steps = run.plan_steps
        total = len(steps) - run.round_start
        actions = fanqie.task_actions()
        if any(step.task_id not in TASK_RULES or step.task_id not in actions for step in steps[run.cursor:]):
            raise ClaimError("本轮任务适配已变化，请重新扫描。")
        blocked_rounds = {
            steps[result.step_index].task_id for result in run.results
            if result.step_index is not None and run.round_start <= result.step_index < run.cursor
            and steps[result.step_index].round_completed is not None and result.status != "verified"
        }
        for index in range(run.cursor, len(steps)):
            if should_stop():
                run.status, run.message = "stopped", "已停止后续任务。"
                return
            step = steps[index]
            position = index - run.round_start + 1
            event = {"round_number": run.scans if automatic else 0, "total": total}
            if step.task_id in blocked_rounds:
                self._complete_step(fanqie, run, TaskResult(step.title, "not_attempted", detail="前一轮未完成，停止后续红包轮次"))
                publish("跳过后续轮次", processed=position, **event)
                continue
            run.active_step = step.title
            self.history.save(run)
            progress(f"正在执行 {step.title}")
            publish("正在执行", step=step, processed=position - 1, **event)
            fanqie.journal.step_owner = (run.run_id, index)
            try:
                result = self._perform_step(fanqie, step, actions)
            finally:
                fanqie.journal.step_owner = None
            run.pending_count = len(fanqie.journal.entries)
            if automatic and result.status != "verified" and run.pending_count == 1:
                progress(f"正在补核 {step.title} 的官方金币明细")
                self.history.save(run)
                publish("正在补核", step=step, processed=position - 1, **event)
                result = self._recheck_step(fanqie, step, result)
                run.pending_count = len(fanqie.journal.entries)
            if result.status == "verified":
                self._complete_step(fanqie, run, result)
                publish("已处理", processed=position, **event)
                if run.pending_count == 0:
                    continue
            if run.pending_count or result.status not in CONTINUABLE_OUTCOMES:
                if run.cursor == index:
                    run.set_step_result(index, result)
                block = "有待核账回执" if run.pending_count else (result.detail or "页面或结果未确认")
                if run.pending_count and result.detail:
                    block = f"{block}（{result.detail}）"
                run.status, run.message = "paused", f"{step.title}：{block}，后续任务已暂停。"
                self.history.save(run)
                publish("执行暂停", step=step, processed=run.cursor - run.round_start, **event)
                return
            self._complete_step(fanqie, run, result)
            if step.round_completed is not None:
                blocked_rounds.add(step.task_id)
            publish("已处理", processed=position, **event)

    def _complete_step(self, fanqie, run: RunRecord, result: TaskResult) -> None:
        run.set_step_result(run.cursor, result)
        run.cursor += 1
        run.active_step = ""
        self.history.save(run)
        self._clear_saved_receipts(fanqie, run)

    def _clear_saved_receipts(self, fanqie, run: RunRecord) -> None:
        saved = {item.step_index for item in run.results if item.status == "verified" and not item.previous}
        for entry in list(fanqie.journal.entries.values()):
            owner = entry.get("owner")
            if (owner and owner[0] == run.run_id and owner[1] < run.cursor
                    and owner[1] in saved and "verified" in entry):
                fanqie.journal.clear(tuple(entry["record"]))
        pending = len(fanqie.journal.entries)
        if run.pending_count != pending:
            run.pending_count = pending
            self.history.save(run)

    def _recover_receipts(self, fanqie, run: RunRecord, publish) -> bool:
        self._clear_saved_receipts(fanqie, run)
        owner = [run.run_id, run.cursor]
        entries = list(fanqie.journal.entries.values())
        if any(entry.get("owner") and entry["owner"] != owner for entry in entries):
            run.status, run.message = "paused", "有属于其他步骤的待核账记录，请核对对应的运行。"
            return False
        if sum(entry.get("owner") == owner for entry in entries) > 1:
            run.status, run.message = "paused", "同一步骤存在多笔待核账回执，请先核对官方明细。"
            return False
        for entry in entries:
            if entry.get("owner") == owner and entry.get("dispatched") is False and "verified" not in entry:
                fanqie.journal.clear(tuple(entry["record"]))
        run.pending_count = len(fanqie.journal.entries)
        if not run.pending_count:
            return True

        step = run.plan_steps[run.cursor] if run.cursor < len(run.plan_steps) else None
        publish("恢复前核账", round_number=run.scans, step=step,
                processed=run.cursor - run.round_start, total=len(run.plan_steps) - run.round_start)
        entries = list(fanqie.journal.entries.values())
        if all("verified" in entry for entry in entries):
            outcomes = [{**entry["verified"], "task": entry["task"], "owner": entry["owner"]} for entry in entries]
        else:
            fanqie.prepare_recovery()
            outcomes = fanqie.reconcile_pending()
        for outcome in outcomes:
            if outcome.get("owner") == owner and step is not None:
                result = TaskResult.from_outcome(step.title, outcome, step.expected_coins)
                if result.status == "verified":
                    self._complete_step(fanqie, run, result)
                else:
                    run.set_step_result(run.cursor, result)
            elif not outcome.get("owner") and outcome["status"] == "verified":
                result = TaskResult.from_outcome(outcome["task"], outcome)
                result.previous = True
                run.results.append(result)
        run.pending_count = len(fanqie.journal.entries)
        if run.pending_count:
            run.status, run.message = "paused", "官方明细尚未确认上一笔到账，后续步骤暂缓。"
        self.history.save(run)
        return run.pending_count == 0

    def resume(
        self, run_id: str, serial: str, should_stop: Callable[[], bool], progress: Callable[[str], None],
        *, on_update: Callable[[ExecutionProgress], None] | None = None, reconcile_only: bool = False,
    ) -> RunRecord:
        with self.session(serial) as fanqie:
            run = next((item for item in self.history.load() if item.run_id == run_id), None)
            if run is None or not run.resumable:
                raise ClaimError("这次运行已结束或没有可恢复的步骤。")
            if run.device_identity != fanqie.identity:
                raise ClaimError("当前连接的手机与上次运行不一致，请连接原设备。")
            run.status, run.message, run.ended_at = "running", "", None
            self.history.save(run)
            publish = self._progress_publisher(run, on_update)
            step = run.plan_steps[run.cursor] if run.cursor < len(run.plan_steps) else None
            publish("准备恢复", round_number=run.scans, step=step, processed=run.cursor - run.round_start,
                    total=len(run.plan_steps) - run.round_start)
            try:
                if self._recover_receipts(fanqie, run, publish):
                    if reconcile_only:
                        if run.kind == "领取" and run.cursor == len(run.plan_steps):
                            run.status, run.message = "complete", "已核对并完成上次选中的任务。"
                        else:
                            run.status, run.message = "paused", "已核对待到账记录，可以继续剩余步骤。"
                    elif run.kind == "整页自动":
                        self._run_automatic(serial, fanqie, run, should_stop, progress, publish)
                    else:
                        if run.cursor < len(run.plan_steps):
                            fanqie.prepare_recovery()
                            self._execute_plan(fanqie, run, should_stop, progress, publish)
                        if run.status == "running":
                            run.status, run.message = "complete", "已完成上次选中的任务。"
            except (ClaimError, OSError, ValueError) as error:
                run.status, run.message = "paused", str(error)
            finally:
                run.pending_count = len(fanqie.journal.entries)
            return self._finish_run(run)

    @staticmethod
    def _progress_publisher(run: RunRecord, on_update: Callable[[ExecutionProgress], None] | None):
        def publish(phase: str, **details) -> None:
            if on_update is None:
                return
            latest = ""
            if run.results:
                item = run.results[-1]
                result_label = RESULT_LABELS.get(item.status, item.status)
                latest = f"{item.task} · {result_label}"
                if item.coins is not None:
                    latest += f" +{item.coins} 金币"
                elif item.detail:
                    latest += f" · {item.detail}"
            on_update(ExecutionProgress(
                phase=phase, confirmed_coins=run.confirmed_coins,
                pending_count=run.pending_count, latest_result=latest, **details,
            ))
        return publish

    @staticmethod
    def _steps(row: TaskRow) -> tuple[TaskStep, ...]:
        return task_steps(row.task_id, row.title, row.expected_coins, row.completed_rounds)

    @staticmethod
    def _perform_step(fanqie, step: TaskStep, actions: dict) -> TaskResult:
        try:
            fanqie.prepare_task_step()
            outcome = fanqie.execute_task_step(step, actions)
            return TaskResult.from_outcome(step.title, outcome, step.expected_coins)
        except Exception as error:
            status = "pending_receipt" if fanqie.journal.entries else "error"
            return TaskResult(step.title, status, detail=str(error))

    def automatic(
        self, serial: str, device_label: str, should_stop: Callable[[], bool], progress: Callable[[str], None],
        *, on_update: Callable[[ExecutionProgress], None] | None = None,
    ) -> RunRecord:
        run = RunRecord(uuid4().hex, local_date(), "整页自动", device_label, status="running")
        self.history.save(run)
        try:
            with self.session(serial) as fanqie:
                self._bind_run(fanqie, run)
                try:
                    publish = self._progress_publisher(run, on_update)
                    if self._recover_receipts(fanqie, run, publish):
                        self._run_automatic(serial, fanqie, run, should_stop, progress, publish)
                finally:
                    run.pending_count = len(fanqie.journal.entries)
        except Exception as error:
            run.status = "paused"
            run.message = str(error)
        return self._finish_run(run)

    def _run_automatic(self, serial, fanqie, run, should_stop, progress, publish) -> None:
        if should_stop():
            run.status, run.message = "stopped", "已停止本轮执行。"
            return
        fanqie.prepare_recovery()
        self._execute_plan(fanqie, run, should_stop, progress, publish, automatic=True)
        if run.status != "running":
            return

        observed = {}
        for round_number in count(run.scans + 1):
            if should_stop():
                run.status, run.message = "stopped", "已停止后续扫描和执行。"
                return
            progress(f"第 {round_number} 轮扫描福利页")
            publish("扫描福利页", round_number=round_number)
            fanqie.prepare_task_step()
            snapshot = self._snapshot(serial, fanqie)
            run.scans = round_number
            run.scan_complete = snapshot.reached_footer
            observed.update({row.task_id: row for row in snapshot.rows if row.visible})
            attempted = self._attempted_steps(run)
            run.task_summary = self._task_summary(snapshot, observed, attempted)
            self.history.save(run)
            if not snapshot.reached_footer:
                publish("扫描未完成", round_number=round_number, snapshot=snapshot)
                run.status, run.message = "paused", "本次扫描未读到页底，保留清单并暂停执行。"
                return

            selected = set(snapshot.selectable_ids)
            steps = tuple(
                step for row in snapshot.plan(selected) for step in self._remaining_steps(row, attempted)
            ) if selected else ()
            publish("扫描完成", round_number=round_number, total=len(steps), snapshot=snapshot)
            if not steps:
                run.status, run.message = "complete", "已扫到页底，本轮无新增可执行档位。"
                return
            run.round_start = len(run.plan_steps)
            run.plan_steps.extend(steps)
            run.planned_tasks += tuple(step.title for step in steps)
            self.history.save(run)
            self._execute_plan(fanqie, run, should_stop, progress, publish, automatic=True)
            attempted = self._attempted_steps(run)
            current = next((result for result in run.results if result.step_index == run.cursor), None)
            if current is not None and current.status != "not_attempted":
                attempted[run.plan_steps[run.cursor].opportunity] = current
            run.task_summary = self._task_summary(snapshot, observed, attempted)
            self.history.save(run)
            if run.status != "running":
                return

    @staticmethod
    def _attempted_steps(run: RunRecord) -> dict:
        return {
            run.plan_steps[result.step_index].opportunity: result for result in run.results
            if result.step_index is not None and result.step_index < run.cursor
        }

    @staticmethod
    def _recheck_step(fanqie, step: TaskStep, result: TaskResult) -> TaskResult:
        try:
            fanqie.prepare_task_step()
            outcomes = fanqie.reconcile_pending()
        except (ClaimError, OSError, ValueError) as error:
            return TaskResult(step.title, "pending_receipt", detail=f"{result.detail}。补核中断：{error}")
        if len(outcomes) != 1:
            return result
        outcome, = outcomes
        verified = TaskResult.from_outcome(step.title, outcome, step.expected_coins)
        if verified.status == "verified":
            return verified
        return TaskResult(step.title, "pending_receipt", detail=f"{result.detail}。补核：{verified.detail}")

    def _task_summary(self, snapshot, observed, attempted) -> list[TaskResult]:
        summary = []
        for row in snapshot.rows:
            group = "吃饭补贴" if row.task_id in {"吃饭补贴", "吃饭补贴升级"} else row.task_id
            attempts = [result for key, result in attempted.items() if key[0] == group]
            status = row.status.value
            detail = row.detail
            if row.mode == TaskMode.EXCLUDED:
                status = TaskStatus.EXCLUDED.value
            if not row.visible:
                known = observed.get(row.task_id)
                source = f"前次扫描：{known.detail}" if known else row.detail
                detail = f"本次未识别。{source}"
            if attempts:
                notes = "；".join(
                    f"{result.task}：{RESULT_LABELS.get(result.status, result.status)}"
                    + (f"（{result.detail}）" if result.detail else "")
                    for result in attempts
                )
                detail = f"{detail}。本轮：{notes}"
                if any(result.status not in CONTINUABLE_OUTCOMES for result in attempts):
                    status = RESULT_LABELS.get(attempts[-1].status, attempts[-1].status)
                elif not row.visible or (row.selectable and not self._remaining_steps(row, attempted)):
                    status = "本轮已处理"
            summary.append(TaskResult(row.title, status, detail=detail))
        return summary

    def _remaining_steps(self, row: TaskRow, attempted: dict) -> tuple[TaskStep, ...]:
        steps = self._steps(row)
        if row.mode == TaskMode.ROUNDS and steps[0].opportunity in attempted:
            return ()
        return tuple(step for step in steps if step.opportunity not in attempted)

    def reconcile(self, serial: str, device_label: str) -> RunRecord:
        with self.session(serial) as fanqie:
            if any(entry.get("owner") for entry in fanqie.journal.entries.values()):
                raise ClaimError("这笔回执属于中断的运行，请点击「继续上次执行」先核账。")
            if fanqie.journal.entries:
                fanqie.open_welfare()
            results = [TaskResult.from_outcome(item["task"], item) for item in fanqie.reconcile_pending()]
            pending = len(fanqie.journal.entries)
        run = RunRecord(
            uuid4().hex, local_date(), "核账", device_label,
            results=results, pending_count=pending, ended_at=local_date(),
            message="" if results else "当前设备没有待核账记录。",
        )
        self.history.save(run)
        return run
