from __future__ import annotations

import argparse
from hashlib import sha256 as create_sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile


SOURCE = Path(__file__).resolve().parent
PROJECT = SOURCE.parent
RELEASE = "0.1.3"
PYTHON = "3.13.12"
WHEELS = (
    "opencv_python_headless-4.13.0.92-cp37-abi3-win_amd64.whl",
    "numpy-2.2.6-cp313-cp313-win_amd64.whl",
)
APP_FILES = (
    "fanqie_desktop.py", "desktop_tasks.py", "fanqie_tasks.py", "task_rules.py",
    "adb_connections.py", "coin_claim.py", "ledger_amounts.py",
)
ADB_FILES = ("adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll", "NOTICE.txt", "source.properties")
CRT_FILES = ("msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "msvcp140_atomic_wait.dll",
             "msvcp140_codecvt_ids.dll")


def sha256(path: Path) -> str:
    digest = create_sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def copy_files(source: Path, destination: Path, files: tuple[str, ...]) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    for name in files:
        shutil.copy2(source / name, destination / name)


def stage_python(source: Path, runtime: Path, crt: Path, wheels: tuple[Path, ...]) -> None:
    version = subprocess.check_output(
        [str(source / "python.exe"), "-I", "-c", "import sys;print(sys.version.split()[0])"],
        text=True,
    ).strip()
    if version != PYTHON:
        raise ValueError(f"需要 Windows x64 Python {PYTHON}，找到 {version}")
    copy_files(source, runtime, (
        "python.exe", "pythonw.exe", "python313.dll", "python3.dll",
        "vcruntime140.dll", "vcruntime140_1.dll", "LICENSE.txt",
    ))
    copy_files(crt, runtime, CRT_FILES)
    shutil.copytree(source / "DLLs", runtime / "DLLs", ignore=shutil.ignore_patterns("*.pdb"))
    shutil.copytree(source / "tcl", runtime / "tcl", ignore=shutil.ignore_patterns("*.lib"))
    shutil.copytree(
        source / "Lib", runtime / "Lib",
        ignore=shutil.ignore_patterns("site-packages", "__pycache__", "test", "tests", "idlelib", "ensurepip"),
    )
    subprocess.run([
        sys.executable, "-B", "-m", "pip", "--disable-pip-version-check", "install",
        "--no-index", "--no-cache-dir", "--no-deps", "--no-compile", "--platform", "win_amd64",
        "--implementation", "cp", "--python-version", "3.13", "--abi", "cp313",
        "--target", str(runtime / "Lib" / "site-packages"), *map(str, wheels),
    ], check=True)
    (runtime / "python313._pth").write_text(
        ".\nDLLs\nLib\nLib\\site-packages\n..\\app\n", encoding="ascii"
    )


def stage_app(package: Path, args, wheels: tuple[Path, ...]) -> None:
    copy_files(PROJECT, package / "app", APP_FILES)
    copy_files(SOURCE, package / "app", ("bootstrap.py",))
    assets = package / "app" / "fanqie_templates"
    shutil.copytree(PROJECT / assets.name, assets)
    copy_files(args.adb_dir, package / "adb", ADB_FILES)
    for name in ("Launch.cmd", "Check.cmd"):
        body = (SOURCE / name).read_text(encoding="ascii")
        (package / name).write_bytes(body.replace("\n", "\r\n").encode("ascii"))
    shutil.copy2(SOURCE / "USAGE.md", package / "README.md")
    (package / "THIRD-PARTY.txt").write_text(
        "CPython (including Tcl/Tk): https://github.com/astral-sh/python-build-standalone\n"
        "See runtime/LICENSE.txt and the Tcl/Tk runtime license files.\n\n"
        "NumPy and OpenCV headless: https://pypi.org/project/numpy/ and "
        "https://pypi.org/project/opencv-python-headless/\n"
        "See the wheel distributions' LICENSE files in runtime/Lib/site-packages.\n\n"
        "Android Debug Bridge and AdbWin DLLs: Android SDK Platform-Tools, "
        "https://developer.android.com/tools/releases/platform-tools\n"
        "See adb/NOTICE.txt and adb/source.properties.\n\n"
        "Microsoft Visual C++ app-local runtime: redistributable x64 Microsoft.VC143.CRT files.\n",
        encoding="utf-8",
    )
    (package / "build.json").write_text(json.dumps({
        "release": RELEASE,
        "target": "windows-x64",
        "python": PYTHON,
        "adb_revision": (args.adb_dir / "source.properties").read_text(encoding="utf-8").strip(),
        "adb_sha256": sha256(package / "adb" / "adb.exe"),
        "wheels_sha256": {wheel.name: sha256(wheel) for wheel in wheels},
        "templates": sorted(path.name for path in assets.glob("*.png")),
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the Windows x64 portable release from local runtime artifacts.")
    parser.add_argument("--python-runtime", type=Path, required=True)
    parser.add_argument("--wheel-dir", type=Path, required=True)
    parser.add_argument("--adb-dir", type=Path, required=True)
    parser.add_argument("--vc-crt-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output = args.output.resolve()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    wheels = tuple((args.wheel_dir / name).resolve(strict=True) for name in WHEELS)
    with tempfile.TemporaryDirectory(prefix="fanqie-package-", dir=args.output.parent) as temporary:
        package = Path(temporary) / "FanqieAssistant"
        stage_python(args.python_runtime, package / "runtime", args.vc_crt_dir, wheels)
        stage_app(package, args, wheels)
        archive = Path(temporary) / args.output.name
        with ZipFile(archive, "w", compression=ZIP_DEFLATED, compresslevel=6) as bundle:
            for path in sorted(package.rglob("*")):
                if path.is_file():
                    bundle.write(path, path.relative_to(package.parent).as_posix())
        archive.replace(args.output)
    digest = sha256(args.output)
    args.output.with_name(args.output.name + ".sha256").write_text(
        f"{digest}  {args.output.name}\n", encoding="ascii",
    )
    print(f"{args.output} ({args.output.stat().st_size:,} bytes)")
    print(f"SHA256 {digest}")


if __name__ == "__main__":
    main()
