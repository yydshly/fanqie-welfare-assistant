import io
import json
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET

import coin_claim


PACKAGE = "com.dragon.read"
READ = ("阅读 10 分钟", "+200金币", "领取", "今日可领")
LISTEN = ("听书 5 分钟", "+50金币", "领取", "待领取")
INCOMPLETE = ("阅读 30 分钟", "+300金币", "去完成")
AD_REQUIRED = ("看广告得奖励", "+100金币", "看广告领取")
NEW_TASK = ("新出现的奖励", "+90金币", "领取", "今日可领")


def screen_xml(rows=(), *, balance=100, notice=None, header="福利中心"):
    window = ET.Element("hierarchy", rotation="0")

    def add(parent, text="", *, top=0, clickable=False):
        return ET.SubElement(parent, "node", {
            "package": PACKAGE,
            "text": text,
            "clickable": "true" if clickable else "false",
            "enabled": "true",
            "bounds": f"[0,{top}][400,{top + 50}]",
        })

    root = add(window)
    if header is not None:
        add(root, header)
    add(root, f"金币收益 {balance}")
    for index, (title, reward, button, *states) in enumerate(rows, start=1):
        top = index * 75
        row = add(root, top=top)
        add(row, title, top=top)
        add(row, reward, top=top)
        for state in states:
            add(row, state, top=top)
        add(row, button, top=top, clickable=button != "已领取")
    if notice is not None:
        add(root, notice)
    return ET.tostring(window, encoding="utf-8")


class DeviceStub:
    serial = "coin-claim-test-device"

    def __init__(self, *screens):
        self.screens = iter(screens)
        self.taps = []

    def screen(self, app):
        data = next(self.screens)
        if isinstance(data, Exception):
            raise data
        return coin_claim.Screen(data, app, self.serial)

    def tap(self, rect):
        self.taps.append(rect)


class ClaimAllTest(unittest.TestCase):
    def test_fanqie_does_not_run_video_or_supplement_tasks(self):
        video = ("看视频赚金币", "1265金币", "立即领取", "今日可领")
        water = ("喝水赚金币", "510金币", "立即补领", "今日可领")
        device = DeviceStub(screen_xml([video, water]))

        result, code = coin_claim.claim_all(device, "fanqie")

        self.assertEqual((result["status"], code), ("empty", 0))
        self.assertEqual(device.taps, [])

    def test_fanqie_claims_a_ready_reward_and_checks_the_matching_balance_change(self):
        ready = ("回归奖励", "+23400金币", "立即领取", "今日可领")
        done = ("回归奖励", "+23400金币", "已领取")
        device = DeviceStub(
            screen_xml([ready, INCOMPLETE], balance=0),
            screen_xml([done, INCOMPLETE], balance=23400),
        )

        result, code = coin_claim.claim_all(device, "fanqie")

        self.assertEqual((result["status"], code), ("complete", 0))
        receipt = result["results"][0]
        self.assertEqual(receipt["candidate"]["ready_label"], "今日可领")
        self.assertEqual((receipt["balance_before"], receipt["balance_after"]), (0, 23400))
        self.assertEqual(device.taps, [(0, 75, 400, 125)])

    def test_fanqie_skips_missing_ready_state_and_rounded_amount(self):
        missing_state = ("阅读 10 分钟", "+200金币", "领取")
        rounded_amount = ("回归奖励", "2.3万金币", "立即领取", "今日可领")
        device = DeviceStub(screen_xml([missing_state, rounded_amount]))

        result, code = coin_claim.claim_all(device, "fanqie")

        self.assertEqual((result["status"], code), ("empty", 0))
        self.assertEqual(device.taps, [])

    def test_fanqie_does_not_verify_a_generic_notice_with_a_wrong_amount(self):
        before = screen_xml([READ, LISTEN], balance=100)
        after = screen_xml([LISTEN], balance=150, notice="领取成功")
        device = DeviceStub(before, after, after)

        with patch.object(coin_claim.time, "sleep"):
            result, code = coin_claim.claim_all(device, "fanqie")

        self.assertEqual(code, 2)
        self.assertEqual([item["status"] for item in result["results"]], ["unverified", "not_attempted"])
        self.assertEqual(len(device.taps), 1)

    def test_sign_in_banner_is_not_a_claimable_reward(self):
        sign_in = ("今日签到领 2828 金币", "", "领 2828 金币")
        device = DeviceStub(screen_xml([sign_in]))
        result, code = coin_claim.claim_all(device, "fanqie")

        self.assertEqual((result["status"], code), ("empty", 0))
        self.assertEqual(device.taps, [])

    def test_batch_requires_welfare_page_before_clicking(self):
        device = DeviceStub(screen_xml([READ], header=None))
        with self.assertRaisesRegex(coin_claim.ClaimError, "未确认当前是福利页"):
            coin_claim.claim_all(device, "fanqie")
        self.assertEqual(device.taps, [])

    def test_ocr_preview_lists_visible_claim_labels_without_issuing_claim_ids(self):
        box = [[0, 75], [400, 75], [400, 125], [0, 125]]
        recognize = Mock(return_value=([
            [box, "福利中心", 0.99],
            [box, "领88金币", 0.95],
            [box, "点击领90", 0.93],
            [box, "今日可领", 0.99],
            [box, "去阅读", 0.98],
            [box, "领66金币", 0.24],
        ], None))
        ocr_module = SimpleNamespace(RapidOCR=Mock(return_value=recognize))
        device = DeviceStub(screen_xml())
        with (
            patch.dict(coin_claim.sys.modules, {"rapidocr_onnxruntime": ocr_module}),
            patch.object(coin_claim.sys, "argv", ["coin_claim.py", "scan", "--ocr"]),
            patch.object(coin_claim, "Device", return_value=device),
            patch.object(coin_claim, "find_adb"),
            patch.object(device, "call", create=True, return_value=b"test screenshot"),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(coin_claim.main(), 0)
            result = json.loads(output.getvalue())

        self.assertEqual(result["candidates"], [])
        self.assertEqual([item["label"] for item in result["visual"]["actions"]], ["领88金币", "点击领90"])
        self.assertEqual(result["visual"]["state_labels"], ["今日可领", "去阅读"])
        self.assertTrue(all("id" not in item for item in result["visual"]["actions"]))
        self.assertEqual(device.taps, [])

    def test_ocr_keeps_each_state_at_its_own_position_at_different_resolutions(self):
        for width, height in ((720, 1600), (1080, 2400), (1440, 3200)):
            with self.subTest(width=width, height=height):
                header = [[20, 40], [200, 40], [200, 90], [20, 90]]
                button = [[width * 3 // 4, height // 2], [width - 20, height // 2],
                          [width - 20, height // 2 + 50], [width * 3 // 4, height // 2 + 50]]
                first = [[20, height // 2], [180, height // 2], [180, height // 2 + 50], [20, height // 2 + 50]]
                second = [[20, height * 3 // 4], [180, height * 3 // 4],
                          [180, height * 3 // 4 + 50], [20, height * 3 // 4 + 50]]
                recognition = Mock(return_value=([
                    [header, "福利中心", 0.99],
                    [first, "今日可领", 0.96],
                    [button, "立即领取", 0.99],
                    [second, "今日可领", 0.97],
                ], None))
                ocr_module = SimpleNamespace(RapidOCR=Mock(return_value=recognition))
                device = DeviceStub(screen_xml())
                with (
                    patch.dict(coin_claim.sys.modules, {"rapidocr_onnxruntime": ocr_module}),
                    patch.object(device, "call", create=True, return_value=b"test screenshot"),
                ):
                    result = coin_claim.visual_preview(device, device.screen("fanqie"))

                self.assertEqual(result["actions"][0]["bounds"], [*button[0], *button[2]])
                self.assertEqual(result["state_labels"], ["今日可领"])
                self.assertEqual(
                    [region["bounds"] for region in result["state_regions"]],
                    [[*first[0], *first[2]], [*second[0], *second[2]]],
                )
                self.assertEqual(device.taps, [])

    def test_cli_claims_initial_rewards_after_rows_move(self):
        before = screen_xml([READ, INCOMPLETE, LISTEN, AD_REQUIRED])
        after_first = screen_xml([LISTEN, INCOMPLETE, NEW_TASK, AD_REQUIRED], balance=300)
        after_second = screen_xml([NEW_TASK, INCOMPLETE, AD_REQUIRED], balance=350)
        device = DeviceStub(before, after_first, after_first, after_second)

        with (
            patch.object(coin_claim.sys, "argv", ["coin_claim.py", "claim-all"]),
            patch.object(coin_claim, "Device", return_value=device),
            patch.object(coin_claim, "find_adb"),
            redirect_stdout(io.StringIO()) as output,
        ):
            code = coin_claim.main()
            result = json.loads(output.getvalue())

        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["verified_count"], 2)
        self.assertEqual([item["candidate"]["task"] for item in result["results"]], [READ[0], LISTEN[0]])
        self.assertEqual(device.taps, [(0, 75, 400, 125), (0, 75, 400, 125)])
        self.assertEqual(result["results"][1]["balance_after"], 350)

    def test_still_claimable_after_move_is_not_verified_by_an_unrelated_balance_change(self):
        before = screen_xml([READ, LISTEN])
        after = screen_xml([LISTEN, READ], balance=200)
        device = DeviceStub(before, after, after)
        with patch.object(coin_claim.time, "sleep"):
            result, code = coin_claim.claim_all(device, "fanqie")

        self.assertEqual(code, 2)
        self.assertEqual([item["status"] for item in result["results"]], ["unverified", "not_attempted"])
        self.assertEqual(device.taps, [(0, 75, 400, 125)])

    def test_ambiguous_tasks_are_skipped(self):
        before = screen_xml([READ, READ, LISTEN])
        after = screen_xml([READ, READ], notice="成功领取50金币")
        device = DeviceStub(before, after)

        result, code = coin_claim.claim_all(device, "fanqie")

        self.assertEqual(code, 2)
        self.assertEqual([item["status"] for item in result["results"]], ["skipped", "skipped", "verified"])
        self.assertEqual(device.taps, [(0, 225, 400, 275)])

    def test_batch_preserves_confirmed_result_when_next_page_cannot_be_read(self):
        before = screen_xml([READ, LISTEN])
        after = screen_xml([LISTEN], balance=300)
        device = DeviceStub(before, after, coin_claim.ClaimError("当前窗口已切换。"))

        result, code = coin_claim.claim_all(device, "fanqie")

        self.assertEqual(code, 2)
        self.assertEqual(result["verified_count"], 1)
        self.assertEqual(result["results"][1]["status"], "not_attempted")
        self.assertEqual(result["message"], "当前窗口已切换。")
        self.assertEqual(len(device.taps), 1)

    def test_new_reward_does_not_replace_a_missing_original(self):
        before = screen_xml([READ, LISTEN])
        after = screen_xml([NEW_TASK], balance=300)
        device = DeviceStub(before, after, after)

        result, code = coin_claim.claim_all(device, "fanqie")

        self.assertEqual(code, 2)
        self.assertEqual([item["status"] for item in result["results"]], ["verified", "skipped"])
        self.assertEqual(len(device.taps), 1)

    def test_empty_page_leaves_completed_and_incomplete_tasks_untouched(self):
        done = (READ[0], READ[1], "已领取")
        device = DeviceStub(screen_xml([done, INCOMPLETE, AD_REQUIRED]))

        result, code = coin_claim.claim_all(device, "fanqie")

        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "empty")
        self.assertEqual(result["initial_count"], 0)
        self.assertEqual(device.taps, [])

    def test_single_claim_still_rejects_a_stale_button_id(self):
        before = screen_xml([READ, LISTEN])
        after = screen_xml([LISTEN, READ])
        device = DeviceStub(before, after)
        target = device.screen("fanqie").candidates()[0]

        with self.assertRaises(coin_claim.ClaimError):
            coin_claim.claim(device, "fanqie", target.id)

        self.assertEqual(device.taps, [])


if __name__ == "__main__":
    unittest.main()
