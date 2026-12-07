from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


PACKAGE = Path(__file__).resolve().parents[1]
RUNTIME = PACKAGE / "runtime"
ADB = PACKAGE / "adb" / "adb.exe"


def configure_environment() -> None:
    windows = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    os.environ["PATH"] = os.pathsep.join(map(str, (RUNTIME, ADB.parent, windows / "System32", windows)))
    for key in ("PYTHONHOME", "PYTHONPATH", "TCL_LIBRARY", "TK_LIBRARY", "ANDROID_HOME",
                "ANDROID_SDK_ROOT", "ADB_SERVER_SOCKET", "ADB_SERVER_PORT", "ANDROID_ADB_SERVER_PORT"):
        os.environ.pop(key, None)
    os.environ["TCL_LIBRARY"] = str(RUNTIME / "tcl" / "tcl8.6")
    os.environ["TK_LIBRARY"] = str(RUNTIME / "tcl" / "tk8.6")


def package_file(path: str | Path, label: str) -> str:
    actual = Path(path).resolve()
    if not actual.is_relative_to(PACKAGE):
        raise RuntimeError(f"{label}加载了包外文件，请完整解压后再启动。\n{actual}")
    return str(actual)


def native_libraries() -> dict[str, str]:
    get_handle = ctypes.windll.kernel32.GetModuleHandleW
    get_handle.argtypes = [wintypes.LPCWSTR]
    get_handle.restype = wintypes.HMODULE
    get_path = ctypes.windll.kernel32.GetModuleFileNameW
    get_path.argtypes = [wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]
    get_path.restype = wintypes.DWORD
    python_dll = f"python{sys.version_info.major}{sys.version_info.minor}.dll"
    result = {}
    for name in (python_dll, "tcl86t.dll", "tk86t.dll", "vcruntime140.dll",
                 "vcruntime140_1.dll", "msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll"):
        handle = get_handle(name)
        if handle:
            buffer = ctypes.create_unicode_buffer(32768)
            if not get_path(handle, buffer, len(buffer)):
                raise ctypes.WinError()
            result[name] = package_file(buffer.value, name)
    for name in (python_dll, "tcl86t.dll", "tk86t.dll"):
        if name not in result:
            raise RuntimeError(f"缺少运行库 {name}，请重新解压便携包。")
    return result


def run_adb(*args: str) -> str:
    completed = subprocess.run(
        [str(ADB), *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=12, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if completed.returncode:
        raise RuntimeError((completed.stderr or completed.stdout).strip() or "ADB 返回错误")
    return completed.stdout.strip()


def check_runtime(root) -> dict:
    import cv2
    import numpy
    import tkinter

    from desktop_tasks import RunHistory
    from fanqie_tasks import TEMPLATES, scaled_template

    executable = package_file(sys.executable, "Python")
    if Path(sys.base_prefix).resolve() != RUNTIME or not sys.flags.isolated:
        raise RuntimeError("Python 未从便携运行时以隔离模式启动，请使用包内的 Launch.cmd。")
    for entry in sys.path:
        package_file(entry, "Python 模块搜索路径")
    manifest = json.loads((PACKAGE / "build.json").read_text(encoding="utf-8"))
    missing = set(manifest["templates"]) - {asset.name for asset in TEMPLATES.glob("*.png")}
    if missing:
        raise RuntimeError(f"任务模板缺少 {len(missing)} 个文件，请重新完整解压。")
    sample = scaled_template("welfare", 1.0)
    _, score, _, _ = cv2.minMaxLoc(cv2.matchTemplate(sample, sample, cv2.TM_CCOEFF_NORMED))
    if score < 0.99 or numpy.count_nonzero(sample) == 0:
        raise RuntimeError("OpenCV 模板匹配自检失败。")
    state = RunHistory().directory
    state.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryFile(dir=state) as file:
        file.write(b"Fanqie")
    if not ADB.is_file():
        raise RuntimeError("便携包缺少 adb.exe，请重新完整解压。")
    version = "\n".join(run_adb("version").splitlines()[:2])
    return {
        "release": manifest["release"],
        "python": sys.version.split()[0],
        "executable": executable,
        "python_prefix": str(RUNTIME),
        "python_search_paths": sys.path,
        "tk": root.tk.eval("package present Tk"),
        "tcl_library": package_file(root.tk.eval("info library"), "Tcl"),
        "tk_library": package_file(str(root.getvar("tk_library")), "Tk"),
        "tkinter_module": package_file(tkinter.__file__, "Tkinter"),
        "opencv": cv2.__version__,
        "opencv_module": package_file(cv2.__file__, "OpenCV"),
        "numpy": numpy.__version__,
        "numpy_module": package_file(numpy.__file__, "NumPy"),
        "native_libraries": native_libraries(),
        "templates": len(manifest["templates"]),
        "adb": str(ADB),
        "adb_version": version,
        "state_directory": str(state),
    }


def check_devices(report: dict, port: int | None) -> None:
    from adb_connections import parse_devices

    options = ("-P", str(port)) if port is not None else ()
    try:
        detected = parse_devices(run_adb(*options, "devices", "-l"))
        report["devices"] = [
            {"model": device.model, "state": device.state, "transport": device.transport}
            for device in detected
        ]
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        report["devices"] = []
        report["device_error"] = str(error)


def print_report(report: dict) -> None:
    print(f"番茄福利助手 {report['release']} 自检通过。Python {report['python']} · Tk {report['tk']} · OpenCV {report['opencv']}")
    print(f"任务模板 {report['templates']} 个，运行记录目录可写。")
    print(report["adb_version"])
    if report.get("device_error"):
        print("ADB 程序可运行，当前设备查询失败。请检查 USB 或无线连接后刷新设备。")
    elif report["devices"]:
        for device in report["devices"]:
            state = {"device": "已可用", "unauthorized": "等待手机授权", "offline": "设备离线"}.get(
                device["state"], device["state"]
            )
            print(f"{device['model'] or '安卓设备'} · {device['transport']} · {state}")
    else:
        print("当前未找到安卓设备。连接手机并完成调试授权后，打开 Launch.cmd 刷新设备。")


def main() -> int:
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true")
    modes.add_argument("--diagnose", action="store_true")
    parser.add_argument("--adb-check-port", type=int)
    args = parser.parse_args()
    if args.adb_check_port is not None and (not args.diagnose or not 1 <= args.adb_check_port <= 65535):
        parser.error("--adb-check-port requires --diagnose and a valid port")
    root = None
    try:
        configure_environment()
        import tkinter as tk
        from fanqie_desktop import FanqieWindow

        root = tk.Tk()
        root.withdraw()
        report = check_runtime(root)
        if args.check or args.diagnose:
            window = FanqieWindow(root, str(ADB), auto_refresh=False)
            root.update_idletasks()
            report["window_title"] = window.root.title()
            check_devices(report, args.adb_check_port)
            if args.diagnose:
                print(json.dumps(report, ensure_ascii=False, indent=2))
            else:
                print_report(report)
            root.destroy()
            return 0
        FanqieWindow(root, str(ADB))
        root.deiconify()
        root.mainloop()
        return 0
    except Exception as error:
        if root is not None:
            root.destroy()
        message = f"番茄福利助手启动自检失败。\n\n{error}\n\n可双击 Check.cmd 查看自检输出。"
        if args.check or args.diagnose:
            print(message, file=sys.stderr)
        else:
            ctypes.windll.user32.MessageBoxW(None, message, "番茄福利助手", 0x10)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
