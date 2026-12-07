import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from adb_connections import AdbConnections, adb_endpoint, parse_devices
from coin_claim import ClaimError
from desktop_tasks import DesktopTasks, RunHistory, RunRecord, TaskGroup, TaskStatus, classify_task
from fanqie_tasks import FLOAT_TASK, PIGGY_TASK, Fanqie, PendingReceipts, Receipt, WATER_RECORD, fanqie_session, pending_path
from task_rules import BROWSE_TASK, Evidence, TaskMode


def task(name, **observations):
    values = {"task": name, "type": "金币活动", "coverage": "mapped"}
    return {**values, **observations}


def verified(amount):
    return {"status": "verified", "before": {"balance": 100}, "after": {"balance": 100 + amount}}


class DesktopTaskTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.history = RunHistory(Path(temp.name))
        self.engine = DesktopTasks("adb", self.history)
        self.phone = Mock()
        self.phone.identity = "phone123"
        self.phone.journal.entries = {}
        self.phone.execute_task_step.side_effect = lambda step, actions: Fanqie.execute_task_step(self.phone, step, actions)
        self.phone.coverage_report.return_value = {
            "status": "scanned_to_footer", "reached_footer": True,
            "known_tasks": [
                task(PIGGY_TASK, evidence=Evidence.DIRECT, expected_coins=88),
                task(FLOAT_TASK, evidence=Evidence.DIRECT, expected_coins=68),
                task(BROWSE_TASK, evidence=Evidence.ENTRY, expected_coins=100),
                task("天天领金币", coverage="excluded", evidence=Evidence.DIRECT, expected_coins=100),
                task("红包10连开", visible_now=False, evidence=Evidence.DIRECT, completed_rounds=0, expected_coins=400),
                task("日常福利", coverage="group"),
            ],
        }

        @contextmanager
        def session(serial):
            self.assertEqual("phone123", serial)
            yield self.phone

        self.engine.session = session

    def test_select_all_covers_direct_claims_browse_is_manually_selectable(self):
        scan = self.engine.scan("phone123")
        self.assertEqual(5, len(scan.rows))
        self.assertEqual((PIGGY_TASK, FLOAT_TASK), scan.ready_ids)
        self.assertEqual((BROWSE_TASK,), tuple(row.task_id for row in scan.plan({BROWSE_TASK})))
        for blocked in ("天天领金币", "红包10连开"):
            with self.assertRaises(ClaimError):
                scan.plan({blocked})
        self.phone.task_actions.assert_not_called()

    def test_unstarted_automatic_run_does_not_block_a_new_selected_plan(self):
        self.history.save(RunRecord("empty-run", "2026-12-07T14:00:00+08:00", "整页自动", "Android",
                                    status="paused", device_identity="phone123"))
        self.phone.task_actions.return_value = {PIGGY_TASK: Mock()}
        self.phone.claim_chest.return_value = verified(88)
        scan = self.engine.scan("phone123")
        run = self.engine.execute(scan, {PIGGY_TASK}, "Android", lambda: False, Mock())
        self.assertEqual(("complete", 88), (run.status, run.confirmed_coins))

    def test_plan_runs_claims_before_tasks_that_require_timed_activity(self):
        self.phone.coverage_report.return_value["known_tasks"] = [
            task("读书挑战赛", evidence=Evidence.ENTRY),
            task("签到领金币", evidence=Evidence.DIRECT, expected_coins=7068),
        ]
        scan = self.engine.scan("phone123")
        self.assertEqual([row.task_id for row in scan.plan(set(scan.selectable_ids))], ["签到领金币", "读书挑战赛"])

    def test_execute_only_selected_and_save_official_result(self):
        scan = self.engine.scan("phone123")
        browse = Mock(return_value=verified(100))
        self.phone.task_actions.return_value = {BROWSE_TASK: browse}
        run = self.engine.execute(scan, {BROWSE_TASK}, "Android", lambda: False, Mock())
        browse.assert_called_once_with()
        self.phone.claim_chest.assert_not_called()
        self.assertEqual(100, run.confirmed_coins)
        saved, = self.history.load()
        self.assertEqual(100, saved.confirmed_coins)
        self.assertEqual("官方金币收益 100 → 200", saved.results[0].detail)

    def test_home_classifies_the_current_reading_action(self):
        reading = classify_task(task("读书挑战赛", evidence=Evidence.ENTRY))
        ready = classify_task(task("读书挑战赛", evidence=Evidence.DIRECT, expected_coins=105))
        waiting = classify_task(task("读书挑战赛", evidence=Evidence.WAITING))
        self.assertEqual((TaskGroup.TIMED, 70, "阅读约 70 秒"),
                         (reading.group, reading.estimated_seconds, reading.action_label))
        self.assertEqual((TaskGroup.DIRECT, None), (ready.group, ready.estimated_seconds))
        self.assertEqual((TaskGroup.WAITING, "—"), (waiting.group, waiting.action_label))

    def test_selected_execution_progress_uses_step_result_for_coins(self):
        scan = self.engine.scan("phone123")
        self.phone.claim_chest.return_value = verified(88)
        self.phone.task_actions.return_value = {PIGGY_TASK: Mock(), BROWSE_TASK: Mock(return_value=verified(100))}
        updates = []
        run = self.engine.execute(scan, {PIGGY_TASK, BROWSE_TASK}, "Android", lambda: False, Mock(),
                                  on_update=updates.append)
        started = [update for update in updates if update.phase == "正在执行"]
        self.assertEqual((BROWSE_TASK, 60, 1, 2, 88),
                         (started[1].step.task_id, started[1].step.estimated_seconds, started[1].processed,
                          started[1].total, started[1].confirmed_coins))
        self.assertEqual((2, 188, 0), (updates[-1].processed, updates[-1].confirmed_coins, updates[-1].pending_count))
        self.assertEqual("complete", run.status)

    def test_unverified_receipt_blocks_rest_of_batch_and_can_reconcile(self):
        scan = self.engine.scan("phone123")

        def pending(*args, **kwargs):
            self.phone.journal.entries["entry"] = {}
            return {"status": "unverified"}

        self.phone.task_actions.return_value = {PIGGY_TASK: Mock(), FLOAT_TASK: Mock()}
        self.phone.claim_chest.side_effect = pending
        run = self.engine.execute(scan, set(scan.ready_ids), "Android", lambda: False, Mock())
        self.phone.claim_chest.assert_called_once_with(PIGGY_TASK, expected_amount=88)
        self.assertEqual(["unverified", "not_attempted"], [row.status for row in run.results])
        self.assertEqual((1, 0), (run.pending_count, run.confirmed_coins))
        with self.assertRaises(ClaimError):
            self.engine.scan("phone123").plan(set(scan.ready_ids))
        self.phone.journal.entries.clear()
        self.phone.reconcile_pending.return_value = [{"task": PIGGY_TASK, **verified(88)}]
        reconciliation = self.engine.reconcile("phone123", "Android")
        self.assertEqual(88, reconciliation.confirmed_coins)

    def test_device_change_invalidates_plan_before_navigation(self):
        scan = self.engine.scan("phone123")
        self.phone.identity = "another_phone"
        self.phone.open_welfare.reset_mock()
        run = self.engine.execute(scan, {PIGGY_TASK}, "Android", lambda: False, Mock())
        self.phone.open_welfare.assert_not_called()
        self.assertEqual("not_attempted", run.results[0].status)

    def test_status_requires_evidence_and_rejects_video(self):
        rows = [
            (task("红包10连开", evidence=Evidence.VIDEO, completed_rounds=4), TaskStatus.VIDEO),
            (task("红包10连开", evidence=Evidence.DONE, completed_rounds=10), TaskStatus.DONE),
            (task("红包10连开", evidence=Evidence.DIRECT, completed_rounds=5, expected_coins=400), TaskStatus.REVIEW),
            (task("喝水赚金币", evidence=Evidence.VIDEO), TaskStatus.VIDEO),
            (task("阅读看剧奖励", coverage="unmapped", evidence=Evidence.DIRECT), TaskStatus.UNSUPPORTED),
            (task(FLOAT_TASK, evidence=Evidence.WAITING, observed_state="cooldown"), TaskStatus.WAITING),
            (task("老用户7天回归礼", evidence=Evidence.DONE), TaskStatus.DONE),
            (task("抽奖必中金币"), TaskStatus.REVIEW),
            (task("每天定时领奖", evidence=Evidence.ENTRY), TaskStatus.WINDOW),
            (task("吃饭补贴", evidence=Evidence.ENTRY), TaskStatus.DETAIL),
        ]
        for item, expected in rows:
            with self.subTest(task=item["task"]):
                self.assertEqual(expected, classify_task(item).status)

    def test_pending_task_keeps_observed_state_and_explains_the_condition(self):
        row = classify_task(task(
            "读书挑战赛", observed_state="首档已完成", execution_note="后续需完成页面显示的章节数。",
        ))
        self.assertEqual(row.detail, "首档已完成。后续需完成页面显示的章节数。")
        self.assertFalse(row.selectable)

        row = classify_task(task(
            "红包10连开", observed_state="已开 5/10", evidence=Evidence.VIDEO,
            execution_note="后续轮次等待解锁。",
        ))
        self.assertEqual(row.status, TaskStatus.VIDEO)
        self.assertEqual(row.detail, "已开 5/10。后续轮次等待解锁。")
        self.assertFalse(row.selectable)

    def test_window_precedes_chest_and_safe_change_does_not_stop_independent_tasks(self):
        timed = "每天定时领奖"
        self.phone.coverage_report.return_value["known_tasks"].append(task(timed, evidence=Evidence.ENTRY))
        scan = self.engine.scan("phone123")
        self.assertNotIn(timed, scan.ready_ids)
        self.assertIn(timed, scan.selectable_ids)
        self.assertEqual(TaskMode.WINDOW, next(row.mode for row in scan.rows if row.task_id == timed))
        self.phone.task_actions.return_value = {
            timed: Mock(return_value={"status": "next_window"}),
            PIGGY_TASK: Mock(),
            BROWSE_TASK: Mock(return_value=verified(100)),
        }
        self.phone.claim_chest.return_value = {"status": "condition_changed"}
        run = self.engine.execute(scan, {BROWSE_TASK, PIGGY_TASK, timed}, "Android", lambda: False, Mock())
        self.assertEqual([timed, PIGGY_TASK, BROWSE_TASK], [row.task for row in run.results])
        self.assertEqual(["next_window", "condition_changed", "verified"], [row.status for row in run.results])
        self.assertEqual(100, run.confirmed_coins)

    def test_red_rounds_stop_after_changed_progress_and_preserve_verified_receipts(self):
        red = "红包10连开"
        self.phone.coverage_report.return_value["known_tasks"][-2] = task(
            red, evidence=Evidence.DIRECT, completed_rounds=1, expected_coins=400,
        )
        scan = self.engine.scan("phone123")
        self.phone.task_actions.return_value = {red: Mock(), BROWSE_TASK: Mock(return_value=verified(100))}
        self.phone.claim_red_round.side_effect = [verified(400), {"status": "condition_changed"}]
        run = self.engine.execute(scan, {red, BROWSE_TASK}, "Android", lambda: False, Mock())
        self.assertEqual(
            [call(last_round=5, expected_completed=1), call(last_round=5, expected_completed=2)],
            self.phone.claim_red_round.call_args_list,
        )
        self.assertEqual(
            ["verified", "condition_changed", "not_attempted", "not_attempted", "verified"], [row.status for row in run.results],
        )
        self.assertEqual(500, self.history.load()[0].confirmed_coins)

    def test_meal_saves_first_receipt_and_stops_if_second_amount_is_unconfirmed(self):
        meal = "吃饭补贴"
        self.phone.coverage_report.return_value["known_tasks"].append(task(meal, evidence=Evidence.ENTRY))
        scan = self.engine.scan("phone123")
        browse = Mock(return_value=verified(100))
        self.phone.task_actions.return_value = {meal: Mock(), BROWSE_TASK: browse}
        self.phone.claim_meal.side_effect = [{"rewards": [verified(79)]}, {"rewards": [verified(45)]}]
        run = self.engine.execute(scan, {meal, BROWSE_TASK}, "Android", lambda: False, Mock())
        self.assertEqual(
            [call(only="晚饭补贴"), call(only="连续吃饭首日奖励")], self.phone.claim_meal.call_args_list,
        )
        self.assertEqual(["verified", "unverified", "not_attempted"], [row.status for row in run.results])
        self.assertEqual(79, run.confirmed_coins)
        browse.assert_not_called()

    def test_unknown_page_stops_before_another_task(self):
        scan = self.engine.scan("phone123")
        self.phone.task_actions.return_value = {PIGGY_TASK: Mock(), BROWSE_TASK: Mock()}
        self.phone.prepare_task_step.side_effect = ClaimError("手机已切换应用")
        run = self.engine.execute(scan, {PIGGY_TASK, BROWSE_TASK}, "Android", lambda: False, Mock())
        self.assertEqual(["error", "not_attempted"], [row.status for row in run.results])
        self.phone.execute_task_step.assert_not_called()

    def test_stop_is_honored_between_red_rounds(self):
        red = "红包10连开"
        self.phone.coverage_report.return_value["known_tasks"][-2] = task(
            red, evidence=Evidence.DIRECT, completed_rounds=0, expected_coins=400,
        )
        scan = self.engine.scan("phone123")
        self.phone.task_actions.return_value = {red: Mock()}
        self.phone.claim_red_round.return_value = verified(400)
        run = self.engine.execute(
            scan, {red}, "Android", lambda: self.phone.claim_red_round.called, Mock(),
        )
        self.phone.claim_red_round.assert_called_once_with(last_round=5, expected_completed=0)
        self.assertEqual(400, run.confirmed_coins)
        self.assertEqual(["verified", *["not_attempted"] * 4], [row.status for row in run.results])

    def sweep_report(self, *activities, complete=True):
        return {
            "status": "scanned_to_footer" if complete else "partial",
            "reached_footer": complete,
            "known_tasks": [*activities, task("天天领金币", coverage="excluded", evidence=Evidence.DIRECT)],
        }

    def test_automatic_rescans_and_only_dispatches_new_opportunities(self):
        floating = task(FLOAT_TASK, evidence=Evidence.DIRECT, expected_coins=68)
        new_browse = task(BROWSE_TASK, evidence=Evidence.ENTRY)
        unseen = task("预约领金币", visible_now=False, evidence=Evidence.ENTRY)
        self.phone.coverage_report.side_effect = [
            self.sweep_report(floating, unseen),
            self.sweep_report(floating, new_browse, unseen),
            self.sweep_report(floating, new_browse, unseen),
        ]
        self.phone.claim_chest.return_value = verified(68)
        browse = Mock(return_value=verified(360))
        self.phone.task_actions.return_value = {FLOAT_TASK: Mock(), BROWSE_TASK: browse}

        updates = []
        run = self.engine.automatic("phone123", "Android", lambda: False, Mock(), on_update=updates.append)

        self.assertEqual(("complete", 3, 428), (run.status, run.scans, run.confirmed_coins))
        scans = [update for update in updates if update.snapshot is not None]
        self.assertEqual([(1, 1, 0), (2, 1, 68), (3, 0, 428)],
                         [(update.round_number, update.total, update.confirmed_coins) for update in scans])
        self.phone.claim_chest.assert_called_once_with(FLOAT_TASK, expected_amount=68)
        browse.assert_called_once_with()
        summary = {row.task: row.status for row in self.history.load()[0].task_summary}
        self.assertEqual("已跳过", summary["天天领金币"])
        self.assertEqual("本次未识别", summary["预约领金币"])
        self.assertEqual("本轮已处理", summary[FLOAT_TASK])

    def test_automatic_reconciles_current_step_without_another_claim(self):
        floating = task(FLOAT_TASK, evidence=Evidence.DIRECT, expected_coins=68)
        self.phone.coverage_report.side_effect = [self.sweep_report(floating), self.sweep_report(floating)]
        self.phone.task_actions.return_value = {FLOAT_TASK: Mock()}

        def claim(*args, **kwargs):
            self.phone.journal.entries["receipt"] = {}
            raise ClaimError("回执遮住页面")

        def reconcile():
            self.phone.journal.entries.clear()
            return [{"task": FLOAT_TASK, **verified(68)}]

        self.phone.claim_chest.side_effect = claim
        self.phone.reconcile_pending.side_effect = reconcile
        run = self.engine.automatic("phone123", "Android", lambda: False, Mock())
        self.assertEqual(("complete", 2, 68, 0), (run.status, run.scans, run.confirmed_coins, run.pending_count))
        self.phone.claim_chest.assert_called_once()
        self.phone.reconcile_pending.assert_called_once()

    def test_automatic_does_not_send_later_steps_if_recheck_fails(self):
        self.phone.coverage_report.return_value = self.sweep_report(
            task(FLOAT_TASK, evidence=Evidence.DIRECT, expected_coins=68),
            task(BROWSE_TASK, evidence=Evidence.ENTRY),
        )
        browse = Mock()
        self.phone.task_actions.return_value = {FLOAT_TASK: Mock(), BROWSE_TASK: browse}

        def claim(*args, **kwargs):
            self.phone.journal.entries["receipt"] = {}
            return {"status": "unverified"}

        self.phone.claim_chest.side_effect = claim
        self.phone.reconcile_pending.return_value = [{"task": FLOAT_TASK, "status": "unverified"}]
        updates = []
        run = self.engine.automatic("phone123", "Android", lambda: False, Mock(), on_update=updates.append)
        self.assertEqual(("paused", 1, 1), (run.status, run.scans, run.pending_count))
        self.assertEqual((1, 0), (updates[-1].pending_count, updates[-1].confirmed_coins))
        browse.assert_not_called()
        summary = {row.task: row.status for row in run.task_summary}
        self.assertEqual("待核账", summary[FLOAT_TASK])
        self.assertEqual("需做任务", summary[BROWSE_TASK])
        browse_note = next(row.detail for row in run.task_summary if row.task == BROWSE_TASK)
        self.assertIn("尚有步骤未下发", browse_note)

    def test_automatic_preserves_partial_scan_without_executing(self):
        self.phone.coverage_report.return_value = self.sweep_report(
            task(FLOAT_TASK, evidence=Evidence.DIRECT, expected_coins=68), complete=False,
        )
        run = self.engine.automatic("phone123", "Android", lambda: False, Mock())
        self.assertEqual(("paused", False), (run.status, run.scan_complete))
        self.assertTrue(run.task_summary)
        self.phone.execute_task_step.assert_not_called()

    def test_automatic_does_not_count_an_older_receipt_as_new_credit(self):
        self.phone.journal.entries = {"old": {}}
        self.phone.coverage_report.return_value = self.sweep_report()

        def reconcile():
            self.phone.journal.entries.clear()
            return [{"task": FLOAT_TASK, **verified(68)}]

        self.phone.reconcile_pending.side_effect = reconcile
        run = self.engine.automatic("phone123", "Android", lambda: False, Mock())
        self.assertEqual(("complete", 0), (run.status, run.confirmed_coins))
        self.assertTrue(run.results[0].previous)

    def test_resume_counts_durable_receipt_once_after_process_exit(self):
        path = self.history.directory / "journal" / "receipts.json"
        self.phone.journal = PendingReceipts(path)
        scan = self.engine.scan("phone123")
        browse = Mock(return_value=verified(100))
        self.phone.task_actions.return_value = {PIGGY_TASK: Mock(), BROWSE_TASK: browse}
        record = ("test_piggy", "+88")

        def close_after_verification(*args, **kwargs):
            journal = self.phone.journal
            before, after = Receipt(100, 0), Receipt(188, 1, True)
            journal.begin(record, PIGGY_TASK, 88, before)
            journal.mark_dispatched()
            journal.confirm(record, before, after)
            raise SystemExit("forced application exit after official verification")

        self.phone.claim_chest.side_effect = close_after_verification
        with self.assertRaises(SystemExit):
            self.engine.execute(scan, {PIGGY_TASK, BROWSE_TASK}, "Android", lambda: False, Mock())
        saved, = self.history.load()
        self.assertTrue(saved.resumable)
        self.assertEqual((0, PIGGY_TASK), (saved.cursor, saved.next_step_title))
        self.phone.journal = PendingReceipts(path)
        updates = []
        resumed = self.engine.resume(saved.run_id, "phone123", lambda: False, Mock(), on_update=updates.append)
        self.assertEqual((saved.run_id, "complete", 2, 188, 0),
                         (resumed.run_id, resumed.status, resumed.cursor, resumed.confirmed_coins, resumed.pending_count))
        self.assertEqual(["verified", "verified"], [result.status for result in resumed.results])
        self.assertEqual([0, 1], [result.step_index for result in resumed.results])
        self.phone.claim_chest.assert_called_once()
        browse.assert_called_once()
        self.assertEqual("恢复前核账", updates[1].phase)
        with self.assertRaisesRegex(ClaimError, "已结束"):
            self.engine.resume(saved.run_id, "phone123", lambda: False, Mock())

    def test_resume_retries_only_checkpoint_that_never_dispatched(self):
        self.phone.journal = PendingReceipts(self.history.directory / "journal" / "receipts.json")
        self.phone.task_actions.return_value = {PIGGY_TASK: Mock(), BROWSE_TASK: Mock(return_value=verified(100))}
        scan = self.engine.scan("phone123")

        def lock_before_tap(*args, **kwargs):
            self.phone.journal.begin(("test_piggy", "+88"), PIGGY_TASK, 88, Receipt(100, 0))
            raise ClaimError("手机已锁屏")

        self.phone.claim_chest.side_effect = lock_before_tap
        paused = self.engine.execute(scan, {PIGGY_TASK, BROWSE_TASK}, "Android", lambda: False, Mock())
        self.assertEqual((0, PIGGY_TASK, 1), (paused.cursor, paused.next_step_title, paused.pending_count))
        self.assertFalse(self.phone.journal.entries["test_piggy"]["dispatched"])
        self.phone.claim_chest.side_effect = None
        self.phone.claim_chest.return_value = verified(88)
        resumed = self.engine.resume(paused.run_id, "phone123", lambda: False, Mock())
        self.assertEqual(("complete", 188, 0), (resumed.status, resumed.confirmed_coins, resumed.pending_count))
        self.phone.reconcile_pending.assert_not_called()

    def test_resume_clears_proof_already_saved_in_history_before_next_step(self):
        self.phone.journal = PendingReceipts(self.history.directory / "journal" / "receipts.json")
        self.phone.task_actions.return_value = {PIGGY_TASK: Mock(), BROWSE_TASK: Mock(return_value=verified(100))}
        scan = self.engine.scan("phone123")
        record = ("test_piggy", "+88")

        def claimed(*args, **kwargs):
            before, after = Receipt(100, 0), Receipt(188, 1, True)
            self.phone.journal.begin(record, PIGGY_TASK, 88, before)
            self.phone.journal.mark_dispatched()
            self.phone.journal.confirm(record, before, after)
            return verified(88)

        self.phone.claim_chest.side_effect = claimed
        with patch.object(self.phone.journal, "clear", side_effect=OSError("exited before clearing receipt")):
            paused = self.engine.execute(scan, {PIGGY_TASK, BROWSE_TASK}, "Android", lambda: False, Mock())
        self.assertEqual((1, 88, 1), (paused.cursor, paused.confirmed_coins, paused.pending_count))
        resumed = self.engine.resume(paused.run_id, "phone123", lambda: False, Mock())
        self.assertEqual(("complete", 188, 0), (resumed.status, resumed.confirmed_coins, resumed.pending_count))
        self.phone.claim_chest.assert_called_once()
        self.phone.reconcile_pending.assert_not_called()

    def test_uncertain_sent_reward_blocks_resume_and_wrong_phone_is_rejected(self):
        self.phone.journal = PendingReceipts(self.history.directory / "journal" / "receipts.json")
        self.phone.task_actions.return_value = {PIGGY_TASK: Mock(), BROWSE_TASK: Mock()}
        scan = self.engine.scan("phone123")
        def usb_disconnected(*args, **kwargs):
            journal = self.phone.journal
            journal.begin(("test_piggy", "+88"), PIGGY_TASK, 88, Receipt(100, 0))
            journal.mark_dispatched()
            raise ClaimError("手机连接断开")

        self.phone.claim_chest.side_effect = usb_disconnected
        paused = self.engine.execute(scan, {PIGGY_TASK, BROWSE_TASK}, "Android", lambda: False, Mock())
        self.phone.identity = "wrong-phone"
        with self.assertRaisesRegex(ClaimError, "不一致"):
            self.engine.resume(paused.run_id, "phone123", lambda: False, Mock())
        self.phone.identity = "phone123"
        self.phone.reconcile_pending.return_value = [{
            "task": PIGGY_TASK, "status": "unverified", "owner": [paused.run_id, 0],
        }]
        resumed = self.engine.resume(paused.run_id, "phone123", lambda: False, Mock())
        self.assertEqual(("paused", 0, 1), (resumed.status, resumed.cursor, resumed.pending_count))
        self.phone.claim_chest.assert_called_once()

    def test_resume_automatic_keeps_round_plan_and_deduplicates_rescan(self):
        chest = task(FLOAT_TASK, evidence=Evidence.DIRECT, expected_coins=68)
        timed = task(BROWSE_TASK, evidence=Evidence.ENTRY)
        self.phone.coverage_report.return_value = self.sweep_report(chest, timed)
        self.phone.claim_chest.return_value = verified(68)
        browse = Mock(return_value=verified(360))
        self.phone.task_actions.return_value = {FLOAT_TASK: Mock(), BROWSE_TASK: browse}
        paused = self.engine.automatic("phone123", "Android", lambda: self.phone.claim_chest.called, Mock())
        self.assertEqual(("stopped", 1, 1, BROWSE_TASK), (paused.status, paused.scans, paused.cursor, paused.next_step_title))
        resumed = self.engine.resume(paused.run_id, "phone123", lambda: False, Mock())
        self.assertEqual(("complete", 2, 2, 428), (resumed.status, resumed.scans, resumed.cursor, resumed.confirmed_coins))
        self.phone.claim_chest.assert_called_once()
        browse.assert_called_once()


class AdbConnectionsTest(unittest.TestCase):
    def test_device_states_and_transports(self):
        usb, wifi, offline = parse_devices(
            "List of devices attached\r\n"
            "phone123\tunauthorized usb:1\r\n"
            "192.168.1.4:12345 device product:x model:OnePlus_Ace_2\r\n"
            "adb-phone123._adb-tls-connect._tcp offline\r\n"
        )
        self.assertEqual(("USB", "无线", "无线"), (usb.transport, wifi.transport, offline.transport))
        self.assertEqual([False, True, False], [item.available for item in (usb, wifi, offline)])
        self.assertIn("OnePlus Ace 2", wifi.label)

    def test_wireless_pairing_places_code_in_stdin(self):
        with patch("adb_connections.find_adb", return_value="adb"), patch(
            "adb_connections.adb_output", return_value=b"Successfully paired",
        ) as output:
            AdbConnections().pair("192.168.1.4:12345", "012345")
        output.assert_called_once_with(
            ["adb", "pair", "192.168.1.4:12345"], input_bytes=b"012345\n", timeout=25,
        )
        for invalid in ("192.168.1.4", "192.168.1.4:0", "192.168.1.4:1234 & adb devices"):
            with self.subTest(endpoint=invalid), self.assertRaises(ClaimError):
                adb_endpoint(invalid)

    def test_wireless_reuses_saved_device_receipt(self):
        with tempfile.TemporaryDirectory() as folder:
            state_dir = Path(folder)
            address = "192.168.1.4:12345"
            legacy = PendingReceipts(state_dir / pending_path(address).name)
            legacy.begin(WATER_RECORD, "喝水赚金币", 94, Receipt(100, 0))
            wireless = SimpleNamespace(serial=address, call=Mock(return_value=b"phone123\r\n"))
            with fanqie_session(wireless, state_dir) as session:
                self.assertEqual("phone123", session.identity)
                self.assertEqual(legacy.entries, session.journal.entries)
            wired = SimpleNamespace(serial="phone123")
            with fanqie_session(wired, state_dir) as session:
                self.assertEqual(legacy.entries, session.journal.entries)


if __name__ == "__main__":
    unittest.main()
