from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import uuid
import xml.etree.ElementTree as ET


APPS = {
    "fanqie": ("com.dragon.read", ("金币",)),
    "fanqie-audio": ("com.xs.fm", ("金币",)),
    "yingyongbao": ("com.tencent.android.qqdownloader", ("金币", "积分")),
}
NUMBER = r"\d+(?:,\d{3})*(?:\.\d+)?(?:万)?"
BOUNDS = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")
GENERIC_CLAIM = {"领取", "立即领取", "点击领取", "领取奖励", "立即领"}
CLAIMED_LABELS = {"已领取", "领取成功", "奖励已领取", "奖励领取成功"}
WELFARE_HEADERS = {"福利中心", "任务中心", "福利专区", "我的福利"}
READY_LABELS = {"今日可领", "待领取", "可领取", "已完成", "已达标"}
OTHER_ACTION = re.compile(
    r"(?:看视频|看广告|观看广告|观看视频|下载|登录)后?领取"
    r"|(?:看|观看|刷)(?:视频|广告)(?:赚金币|领金币|立得|补领)|继续看剧"
    r"|签到(?:后|可|再|才|即可){0,2}领|立即签到"
    r"|再看|再领|待完成|未完成|未达标|去完成|去阅读|去听书|去看|去签到"
    r"|去邀请|去下载|去登录|开宝箱|提现|兑换|支付|购买|充值|翻倍"
)


class ClaimError(Exception):
    pass


def compact(value: str) -> str:
    return "".join(unicodedata.normalize("NFKC", value).split())


def exact_reward_amount(value: str, unit: str) -> int | None:
    match = re.search(rf"(?<![\d.,])(\d+(?:,\d{{3}})*){re.escape(unit)}$", compact(value))
    if match:
        return int(match[1].replace(",", "")) or None
    return None


def labels(node: ET.Element) -> tuple[str, ...]:
    return tuple(
        value for field in ("text", "content-desc")
        if (value := node.get(field, "").strip())
    )


def descendants(node: ET.Element, package: str):
    if node.tag != "node" or node.get("package", package) != package:
        return
    yield node
    for child in node:
        yield from descendants(child, package)


def bounds(node: ET.Element) -> tuple[int, int, int, int] | None:
    match = BOUNDS.fullmatch(node.get("bounds", ""))
    if match:
        left, top, right, bottom = map(int, match.groups())
        if right > left and bottom > top:
            return left, top, right, bottom
    return None


def clickable(node: ET.Element) -> bool:
    return node.get("clickable") == "true" and node.get("enabled") == "true"


def button_labels(node: ET.Element, package: str):
    yield from labels(node)
    while len(node) == 1 and node[0].get("package", package) == package and not clickable(node[0]):
        node = node[0]
        yield from labels(node)


@dataclass(frozen=True)
class Candidate:
    id: str
    button: str
    reward_kind: str
    reward: str
    task: str | None
    bounds: tuple[int, int, int, int]
    ready_label: str | None = None

    def task_key(self) -> tuple[str, str, str] | None:
        if self.task:
            return compact(self.task), self.reward_kind, compact(self.reward)
        return None

    def matches_task(self, other: Candidate) -> bool:
        if key := self.task_key():
            return key == other.task_key()
        return self.id == other.id


class Screen:
    def __init__(self, data: bytes, app: str, serial: str):
        self.package, self.units = APPS[app]
        self.app = app
        self.serial = serial
        try:
            hierarchy = ET.fromstring(data)
        except ET.ParseError as error:
            raise ClaimError("未能读取安卓界面。请解锁手机，打开福利页并等页面稳定后再试。") from error
        self.rotation = hierarchy.get("rotation", "")
        top = hierarchy.findall("node")
        if hierarchy.tag != "hierarchy" or len(top) != 1 or top[0].get("package") != self.package:
            raise ClaimError("当前可操作窗口与所选 App 不一致。请关闭遮挡弹窗并打开对应福利页。")
        self.root = top[0]
        self.nodes = tuple(descendants(self.root, self.package))
        self.parents = {child: node for node in self.nodes for child in node}
        self.unit_pattern = "|".join(self.units)
        self.explicit_claim = re.compile(
            rf"(?:点击|立即)?(?:领取|领)(?:\+?{NUMBER})?(?P<unit>{self.unit_pattern})"
        )
        self.reward_amount = re.compile(
            rf"(?:奖励[:：]?|可领取?)?\+?{NUMBER}(?P<unit>{self.unit_pattern})"
        )

    def is_welfare_page(self) -> bool:
        return any(
            compact(label) in WELFARE_HEADERS
            for node in self.nodes
            for label in labels(node)
        )

    def candidates(self) -> list[Candidate]:
        if not self.is_welfare_page():
            return []
        buttons = {}
        for node in self.nodes:
            if not clickable(node) or not (rect := bounds(node)):
                continue
            texts = tuple(button_labels(node, self.package))
            if any(OTHER_ACTION.search(compact(text)) for text in texts):
                continue
            for text in texts:
                explicit = self.explicit_claim.fullmatch(compact(text))
                if explicit or compact(text) in GENERIC_CLAIM:
                    buttons[node] = (text, explicit, rect)
                    break

        candidates = []
        for node, (text, explicit, rect) in buttons.items():
            row_texts = []
            reward = text
            unit = explicit["unit"] if explicit else None
            container = node
            for _ in range(4):
                subtree = tuple(descendants(container, self.package))
                if container is self.root or any(
                    other in buttons and other is not node for other in subtree
                ):
                    break
                values = list(dict.fromkeys(label for item in subtree for label in labels(item)))
                if any(
                    OTHER_ACTION.search(compact(value)) or compact(value) in CLAIMED_LABELS
                    for value in values
                ):
                    unit = None
                    break
                if not row_texts:
                    row_texts = [value for value in values if compact(value) != compact(text)]
                matches = [
                    (value, match["unit"]) for value in values
                    if (match := self.reward_amount.fullmatch(compact(value)))
                    and (unit is None or unit == match["unit"])
                ]
                if len(matches) > 1:
                    unit = None
                    break
                if matches:
                    reward, unit = matches[0]
                    row_texts = [value for value in values if value not in (text, reward)]
                    break
                if explicit and container is not node and row_texts:
                    break
                if container not in self.parents:
                    break
                container = self.parents[container]
            if unit is None:
                continue
            ready = next((value for value in row_texts if compact(value) in READY_LABELS), None)
            if self.app == "fanqie" and (ready is None or exact_reward_amount(reward, unit) is None):
                continue
            task = next(
                (
                    value for value in row_texts
                    if len(value) <= 40
                    and compact(value) not in READY_LABELS
                    and not self.reward_amount.fullmatch(compact(value))
                ),
                None,
            )
            target = (
                self.serial, self.package, self.rotation, node.get("resource-id", ""),
                rect, text, unit, reward, row_texts,
            )
            key = hashlib.sha256(json.dumps(target, ensure_ascii=False).encode()).hexdigest()[:20]
            candidates.append(Candidate(key, text, unit, reward, task, rect, ready))

        # Two accessibility nodes can represent the same physical button. Only
        # offer coordinates that resolve to one candidate.
        hits = {}
        for candidate in candidates:
            left, top, right, bottom = candidate.bounds
            point = ((left + right) // 2, (top + bottom) // 2)
            hits.setdefault(point, []).append(candidate)
        return sorted(
            (group[0] for group in hits.values() if len(group) == 1),
            key=lambda candidate: (candidate.bounds[1], candidate.bounds[0]),
        )

    def notices(self, unit: str) -> set[str]:
        pattern = re.compile(
            rf"(?:(?:{unit}|奖励)?领取成功[!！]?(?:\+?{NUMBER}{unit})?"
            rf"|{unit}已到账[!！]?|成功领取\+?{NUMBER}{unit})"
        )
        return {
            value for node in self.nodes for text in labels(node)
            if (value := compact(text)) and pattern.fullmatch(value)
        }

    def balance(self, unit: str) -> int | None:
        prefixes = (f"{unit}余额", f"当前{unit}", f"我的{unit}", f"{unit}收益")
        integer = r"(\d+(?:,\d{3})*)"
        inline = re.compile(rf"(?:{'|'.join(prefixes)})[:：]?{integer}(?:{unit})?")
        separate = re.compile(rf"{integer}(?:{unit})?")
        balances = set()
        for node in self.nodes:
            for text in map(compact, labels(node)):
                if match := inline.fullmatch(text):
                    balances.add(int(match[1].replace(",", "")))
                elif text.rstrip(":") in prefixes and (parent := self.parents.get(node)) is not None:
                    if len(parent) != 2:
                        continue
                    for sibling in parent:
                        if sibling is node or sibling.get("package", self.package) != self.package:
                            continue
                        for value in map(compact, labels(sibling)):
                            if match := separate.fullmatch(value):
                                balances.add(int(match[1].replace(",", "")))
        return next(iter(balances)) if len(balances) == 1 else None


def find_adb(specified: str | None) -> str:
    if specified:
        if path := shutil.which(specified):
            return path
        raise ClaimError("找不到 --adb 指定的可执行文件。")
    if path := shutil.which("adb"):
        return path
    roots = [os.environ.get("ANDROID_HOME"), os.environ.get("ANDROID_SDK_ROOT")]
    if local := os.environ.get("LOCALAPPDATA"):
        roots.append(str(Path(local) / "Android" / "Sdk"))
    executable = "adb.exe" if os.name == "nt" else "adb"
    for root in filter(None, roots):
        path = Path(root) / "platform-tools" / executable
        if path.is_file():
            return str(path)
    raise ClaimError("找不到 ADB。请安装 Android SDK Platform-Tools，或用 --adb 指定 adb.exe。")


def adb_output(command: list[str], *, input_bytes: bytes | None = None, timeout: int = 20) -> bytes:
    try:
        result = subprocess.run(
            command, capture_output=True, input=input_bytes, timeout=timeout, check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise ClaimError("ADB 操作失败。请检查设备连接和屏幕状态。") from error
    return result.stdout


def wireless_serial(serial: str) -> bool:
    return ":" in serial or "._adb-tls-connect._tcp" in serial


def claim_identity(device: Device) -> str:
    if not wireless_serial(device.serial):
        return device.serial
    serial = device.call("shell", "getprop", "ro.serialno").decode("utf-8", errors="replace").strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", serial) or serial.lower() in {"unknown", "null"}:
        raise ClaimError("无线设备未返回可核对的设备序列号，请用 USB 连接后再运行。")
    return serial


class Device:
    def __init__(self, executable: str, serial: str | None):
        self.executable = executable
        self.serial = None
        states = {}
        for line in self.call("devices").decode("utf-8", errors="replace").splitlines():
            if "\t" in line:
                device, state = line.split("\t", 1)
                states[device] = state.strip()
        ready = [device for device, state in states.items() if state == "device"]
        if serial:
            if serial not in ready:
                raise ClaimError("指定的安卓设备未连接或未授权 USB 调试。")
            self.serial = serial
        elif len(ready) == 1:
            self.serial = ready[0]
        elif len(ready) > 1:
            raise ClaimError("发现多台已连接的安卓设备，请用 --serial 选定一台。")
        elif "unauthorized" in states.values():
            raise ClaimError("请在手机上允许这台电脑进行 USB 调试。")
        else:
            raise ClaimError("没有已连接且可用的安卓设备。请连接并解锁手机，确认 USB 调试已启用。")

    def call(self, *args: str) -> bytes:
        command = [self.executable]
        if self.serial:
            command.extend(("-s", self.serial))
        return adb_output(command + list(args))

    def screen(self, app: str) -> Screen:
        path = f"/data/local/tmp/coin-claim-{uuid.uuid4().hex}.xml"
        data = self.call(
            "shell", "-T",
            f"uiautomator dump {path} >/dev/null && cat {path}; "
            f'claim_status=$?; rm -f {path}; exit "$claim_status"',
        )
        return Screen(data.strip(), app, self.serial)

    def tap(self, rect: tuple[int, int, int, int]) -> None:
        left, top, right, bottom = rect
        self.call("shell", "input", "tap", str((left + right) // 2), str((top + bottom) // 2))


def visual_preview(device: Device, screen: Screen) -> dict:
    try:
        from rapidocr_onnxruntime import RapidOCR
    except ImportError as error:
        raise ClaimError("截图识别需要本机安装 rapidocr-onnxruntime。") from error

    readings, _ = RapidOCR()(device.call("exec-out", "screencap", "-p"))
    lines = [
        (compact(text), points, float(confidence))
        for points, text, confidence in (readings or ())
        if confidence >= 0.85
    ]
    headers = {"福利中心", "任务中心", "福利"}
    if not any(label in headers for label, _, _ in lines):
        return {"status": "page_unconfirmed", "actions": [], "state_labels": [], "state_regions": []}

    amount_button = re.compile(rf"(?:点击|立即)?(?:领取|领)\+?{NUMBER}(?:{screen.unit_pattern})?")
    states = {"今日可领", "待领取", "已领取", "去完成", "去阅读", "看短剧", "继续看剧", "去签到"}
    actions = []
    state_regions = []
    for label, points, confidence in lines:
        is_state = label in states
        if not is_state and label not in GENERIC_CLAIM and not amount_button.fullmatch(label):
            continue
        xs, ys = zip(*points)
        region = {
            "label": label,
            "bounds": [round(min(xs)), round(min(ys)), round(max(xs)), round(max(ys))],
            "confidence": round(confidence, 3),
        }
        if is_state:
            state_regions.append(region)
        else:
            actions.append({**region, "status": "unverified"})
    return {
        "status": "preview",
        "actions": actions,
        "state_labels": sorted({region["label"] for region in state_regions}),
        "state_regions": state_regions,
    }


@contextmanager
def exclusive_claim(serial: str):
    key = hashlib.sha256(serial.encode()).hexdigest()[:24]
    path = Path(tempfile.gettempdir()) / f"android-coin-claim-{key}.lock"
    with path.open("a+b") as handle:
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ClaimError("这台设备已有一次领取操作在执行，请稍后重新扫描。") from error

        # Closing the handle releases the OS lock even if the process exits early.
        yield


def claim(device: Device, app: str, candidate_id: str) -> tuple[dict, int]:
    with exclusive_claim(claim_identity(device)):
        before = device.screen(app)
        selected = [candidate for candidate in before.candidates() if candidate.id == candidate_id]
        if len(selected) != 1:
            raise ClaimError("领取目标已变化或无法唯一识别。请重新运行 scan。")
        return click_and_verify(device, app, before, selected[0])


def click_and_verify(device: Device, app: str, before: Screen, candidate: Candidate) -> tuple[dict, int]:
    unit = candidate.reward_kind
    expected = exact_reward_amount(candidate.reward, unit) if app == "fanqie" else None
    balance = before.balance(unit)
    prior_notices = before.notices(unit)
    result = {"status": "unverified", "candidate": asdict(candidate)}
    try:
        device.tap(candidate.bounds)
    except ClaimError:
        result["message"] = "点击执行结果不确定，请在 App 中核对收益记录后再试。"
        return result, 2

    for attempt in range(2):
        try:
            after = device.screen(app)
        except ClaimError:
            break
        notices = after.notices(unit) - prior_notices
        if expected is not None:
            notices = {notice for notice in notices if exact_reward_amount(notice, unit) == expected}
        if notices:
            result.update(status="verified", notice=sorted(notices)[0])
            return result, 0
        new_balance = after.balance(unit)
        if (
            balance is not None and new_balance is not None and new_balance > balance
            and (expected is None or new_balance - balance == expected)
        ):
            current = after.candidates()
            if candidate.task_key():
                still_claimable = any(candidate.matches_task(item) for item in current)
            else:
                still_claimable = any(
                    item.bounds == candidate.bounds and item.reward_kind == unit
                    for item in current
                )
            if not still_claimable and after.rotation == before.rotation:
                result.update(status="verified", balance_before=balance, balance_after=new_balance)
                return result, 0
        if attempt == 0:
            time.sleep(0.5)
    result["message"] = "已点击领取。请在 App 的收益记录中确认是否到账。"
    return result, 2


def claim_all(device: Device, app: str) -> tuple[dict, int]:
    with exclusive_claim(claim_identity(device)):
        before = device.screen(app)
        if not before.is_welfare_page():
            raise ClaimError("未确认当前是福利页，请关闭活动弹窗并打开福利中心。")
        initial = before.candidates()
        if not initial:
            return {
                "status": "empty",
                "message": "当前屏幕未识别到可直接领取的金币或积分按钮。",
                "initial_count": 0,
                "verified_count": 0,
                "results": [],
            }, 0

        current = initial
        counts = Counter(candidate.task_key() for candidate in initial)
        results = []
        needs_scan = False
        stop_reason = None
        for original in initial:
            if stop_reason is not None:
                results.append({"status": "not_attempted", "candidate": asdict(original)})
                continue

            key = original.task_key()
            if len(initial) > 1 and (key is None or counts[key] > 1):
                results.append({
                    "status": "skipped",
                    "candidate": asdict(original),
                    "message": "任务描述或奖励无法唯一对应按钮，可用 scan 查看后单独确认。",
                })
                continue

            if needs_scan:
                try:
                    before = device.screen(app)
                    if not before.is_welfare_page():
                        raise ClaimError("当前画面已离开可识别的福利页。")
                except ClaimError as error:
                    stop_reason = str(error)
                    results.append({"status": "not_attempted", "candidate": asdict(original)})
                    continue
                current = before.candidates()
                needs_scan = False

            matches = [candidate for candidate in current if original.matches_task(candidate)]
            if len(matches) != 1:
                results.append({
                    "status": "skipped",
                    "candidate": asdict(original),
                    "message": "重新扫描后，任务已变化或无法唯一识别。",
                })
                continue

            result, code = click_and_verify(device, app, before, matches[0])
            results.append(result)
            if code:
                stop_reason = "上一项领取结果待核对，已暂停本批领取。"
            else:
                needs_scan = True

        verified_count = sum(result["status"] == "verified" for result in results)
        complete = verified_count == len(initial)
        summary = {
            "status": "complete" if complete else "partial",
            "initial_count": len(initial),
            "verified_count": verified_count,
            "results": results,
        }
        if stop_reason is not None:
            summary["message"] = stop_reason
        return summary, 0 if complete else 2


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if stream.encoding and stream.encoding.lower().replace("-", "") != "utf8":
            stream.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="扫描安卓福利页并领取已可领的金币或积分。")
    parser.add_argument("--app", choices=APPS, default="fanqie", help="默认 fanqie（番茄小说）")
    parser.add_argument("--adb", help="ADB 可执行文件路径")
    parser.add_argument("--serial", help="ADB 设备序列号")
    commands = parser.add_subparsers(dest="command", required=True)
    scan_parser = commands.add_parser("scan", help="只读扫描当前福利页")
    scan_parser.add_argument("--ocr", action="store_true", help="附加本机截图文字识别预览")
    claim_parser = commands.add_parser("claim", help="重新核对并点击一个领取目标")
    claim_parser.add_argument("id", help="scan 返回的目标 ID")
    commands.add_parser("claim-all", help="逐项领取本屏最初识别到的奖励")
    args = parser.parse_args()
    try:
        device = Device(find_adb(args.adb), args.serial)
        if args.command == "scan":
            screen = device.screen(args.app)
            candidates = screen.candidates()
            result = {"status": "scanned", "candidates": [asdict(item) for item in candidates]}
            if not screen.is_welfare_page():
                result["message"] = "未确认当前是福利页，请关闭活动弹窗并打开福利中心。"
            elif not candidates:
                result["message"] = "当前屏幕未识别到可直接领取的金币或积分按钮。"
            if args.ocr:
                result["visual"] = visual_preview(device, screen)
            code = 0
        elif args.command == "claim":
            result, code = claim(device, args.app, args.id)
        else:
            result, code = claim_all(device, args.app)
    except (ClaimError, OSError) as error:
        result = {"status": "error", "message": str(error)}
        code = 1

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
