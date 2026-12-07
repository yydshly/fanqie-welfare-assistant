from __future__ import annotations

from dataclasses import dataclass
from ipaddress import ip_address
import re

from coin_claim import ClaimError, adb_output, find_adb, wireless_serial


@dataclass(frozen=True)
class AdbConnection:
    serial: str
    state: str
    model: str | None

    @property
    def transport(self) -> str:
        if wireless_serial(self.serial):
            return "无线"
        return "ADB" if self.serial.startswith("emulator-") else "USB"

    @property
    def available(self) -> bool:
        return self.state == "device"

    @property
    def state_label(self) -> str:
        return {
            "device": "已连接", "unauthorized": "待手机授权",
            "offline": "设备离线",
        }.get(self.state, "设备暂不可用")

    @property
    def label(self) -> str:
        model = self.model.replace("_", " ") if self.model else "安卓设备"
        return f"{model} · {self.transport} · {self.state_label} · {self.serial}"


def parse_devices(output: str) -> list[AdbConnection]:
    devices = []
    for line in output.splitlines():
        fields = line.split()
        if len(fields) < 2 or line.startswith(("*", "List ")):
            continue
        serial, state, *details = fields
        if state not in {"device", "unauthorized", "offline", "recovery", "sideload", "bootloader", "no"}:
            continue
        model = next((value[6:] for value in details if value.startswith("model:") and value[6:]), None)
        devices.append(AdbConnection(serial, state, model))
    return devices


def adb_endpoint(value: str) -> str:
    match = re.fullmatch(r"(\[[0-9A-Fa-f:]+\]|[0-9.]+):([0-9]{1,5})", value.strip())
    if not match:
        raise ClaimError("请输入手机显示的 IP 地址和端口，例如 192.168.1.8:37099。")
    host, port = match.groups()
    try:
        address = ip_address(host.strip("[]"))
    except ValueError as error:
        raise ClaimError("IP 地址格式不正确。") from error
    if not 1 <= int(port) <= 65535:
        raise ClaimError("端口必须在 1 到 65535 之间。")
    host = f"[{address}]" if address.version == 6 else str(address)
    return f"{host}:{int(port)}"


class AdbConnections:
    def __init__(self, executable: str | None = None):
        self.executable = find_adb(executable)

    def devices(self) -> list[AdbConnection]:
        return parse_devices(adb_output([self.executable, "devices", "-l"]).decode("utf-8", errors="replace"))

    def pair(self, address: str, code: str) -> None:
        endpoint = adb_endpoint(address)
        if not re.fullmatch(r"[0-9]{6}", code):
            raise ClaimError("请输入手机显示的六位配对码。")
        try:
            output = adb_output(
                [self.executable, "pair", endpoint], input_bytes=(code + "\n").encode("ascii"), timeout=25
            ).decode("utf-8", errors="replace")
        except ClaimError as error:
            raise ClaimError("无线配对失败，请核对配对地址、配对码和网络。") from error
        if "successfully paired" not in output.lower():
            raise ClaimError("无线配对未确认成功，请检查手机上的配对窗口。")

    def connect(self, address: str) -> None:
        endpoint = adb_endpoint(address)
        output = adb_output([self.executable, "connect", endpoint]).decode("utf-8", errors="replace").lower()
        if not any(line.startswith(("connected to ", "already connected to ")) for line in output.splitlines()):
            raise ClaimError("未连接到手机。请核对无线调试主页的连接地址和网络。")
