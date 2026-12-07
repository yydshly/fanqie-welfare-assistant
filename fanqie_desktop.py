from __future__ import annotations

import argparse
from collections import Counter
from queue import Empty, Queue
from threading import Event, Thread
from time import monotonic
import tkinter as tk
from tkinter import messagebox, ttk

from adb_connections import AdbConnection, AdbConnections
from coin_claim import ClaimError
from desktop_tasks import (
    DesktopTasks, ExecutionProgress, RESULT_LABELS, RunHistory, RunRecord, ScanSnapshot, TaskGroup, TaskStatus,
)


ALL_TASKS = "本次识别"


def show_button(button: ttk.Button, enabled: bool) -> None:
    button.state(["!disabled"] if enabled else ["disabled"])


class FanqieWindow:
    def __init__(self, root: tk.Tk, adb: str | None = None, *, auto_refresh: bool = True):
        self.root = root
        self.adb = adb
        self.connections: AdbConnections | None = None
        self.engine: DesktopTasks | None = None
        self.device: AdbConnection | None = None
        self.devices: dict[str, AdbConnection] = {}
        self.snapshot: ScanSnapshot | None = None
        self.selected: set[str] = set()
        self.runs: dict[str, RunRecord] = {}
        self.history = RunHistory()
        self.busy = False
        self.can_stop = False
        self.closing = False
        self.stop = Event()
        self.messages = Queue()
        self.execution_started: float | None = None
        self.execution_estimate: int | None = None
        self.last_execution_id: str | None = None

        self.device_choice = tk.StringVar()
        self.device_status = tk.StringVar(value="请选择设备")
        self.task_filter = tk.StringVar(value=ALL_TASKS)
        self.scan_text = tk.StringVar(value="连接手机后扫描福利中心")
        self.selection_text = tk.StringVar(value="已选 0 项")
        self.plan_text = tk.StringVar(value="从本次扫描中选择可执行任务。")
        self.status = tk.StringVar(value="准备就绪")
        self.history_message = tk.StringVar(value="执行或核账后显示官方收益结果。")
        self.progress_phase = tk.StringVar()
        self.progress_step = tk.StringVar()
        self.progress_position = tk.StringVar()
        self.progress_receipts = tk.StringVar()
        self.progress_elapsed = tk.StringVar()
        self.progress_detail = tk.StringVar()
        self.resume_detail = tk.StringVar()

        self._build()
        try:
            self.runs = {run.run_id: run for run in self.history.load()}
            self._render_history()
        except ClaimError as error:
            self.history_message.set(str(error))
        self._controls()
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(90, self._drain)
        if auto_refresh:
            self.root.after_idle(self.refresh_devices)

    def _build(self) -> None:
        self.root.title("番茄福利助手")
        self.root.geometry("1120x740")
        self.root.minsize(900, 620)
        self.root.configure(background="#f2f5fa")
        self.root.option_add("*Font", ("Microsoft YaHei UI", 10))
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TFrame", background="#f2f5fa")
        style.configure("TLabel", background="#f2f5fa", foreground="#202b40")
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 17, "bold"))
        style.configure("Heading.TLabel", font=("Microsoft YaHei UI", 13, "bold"))
        style.configure("Hint.TLabel", foreground="#526176")
        style.configure("Surface.TFrame", background="white")
        style.configure("Surface.TLabel", background="white", foreground="#33445e")
        style.configure("SurfaceHeading.TLabel", background="white", foreground="#202b40",
                        font=("Microsoft YaHei UI", 12, "bold"))
        style.configure("SurfaceTotal.TLabel", background="white", foreground="#146044",
                        font=("Microsoft YaHei UI", 12, "bold"))
        style.configure("Summary.TButton", background="#e6eefb", foreground="#23416e", padding=(9, 7))
        style.map("Summary.TButton", background=[("selected", "#cfdef9"), ("active", "#dce9fb")])
        style.configure("Run.Horizontal.TProgressbar", background="#2758b9", troughcolor="#e6edf9")
        style.configure("Primary.TButton", background="#2758b9", foreground="white", padding=(12, 6))
        style.map(
            "Primary.TButton", background=[("disabled", "#dbe1ea"), ("active", "#194692")],
            foreground=[("disabled", "#59667a")],
        )
        style.configure("Treeview", rowheight=31, background="white", fieldbackground="white")
        style.configure("Treeview.Heading", font=("Microsoft YaHei UI", 10, "bold"), padding=(6, 5))
        style.map("Treeview", background=[("selected", "#e3edff")], foreground=[("selected", "#18294a")])

        chrome = ttk.Frame(self.root, padding=(16, 12, 16, 8))
        chrome.pack(fill="x")
        ttk.Label(chrome, text="番茄福利助手", style="Title.TLabel").pack(side="left")
        self.wireless_button = ttk.Button(chrome, text="无线配对", command=self.show_wireless)
        self.wireless_button.pack(side="right", padx=(6, 0))
        self.refresh_button = ttk.Button(chrome, text="刷新设备", command=self.refresh_devices)
        self.refresh_button.pack(side="right", padx=(6, 0))
        self.usb_button = ttk.Button(chrome, text="USB 连接指引", command=self.usb_help)
        self.usb_button.pack(side="right", padx=(6, 0))

        link = ttk.Frame(self.root, padding=(16, 0, 16, 10))
        link.pack(fill="x")
        ttk.Label(link, text="手机").pack(side="left", padx=(0, 7))
        self.device_box = ttk.Combobox(link, textvariable=self.device_choice, state="readonly", width=43)
        self.device_box.pack(side="left", padx=(0, 10))
        self.device_box.bind("<<ComboboxSelected>>", self._device_changed)
        ttk.Label(link, textvariable=self.device_status, style="Hint.TLabel").pack(side="left")

        status_bar = ttk.Frame(self.root, padding=(16, 7))
        status_bar.pack(side="bottom", fill="x")
        ttk.Label(status_bar, textvariable=self.status, style="Hint.TLabel").pack(side="left", fill="x", expand=True)
        self.stop_button = ttk.Button(status_bar, text="停止后续任务", command=self.request_stop)
        self.stop_button.pack(side="right")

        self.tabs = ttk.Notebook(self.root)
        self.tabs.pack(fill="both", expand=True, padx=16)
        self.task_page = ttk.Frame(self.tabs, padding=12)
        self.history_page = ttk.Frame(self.tabs, padding=12)
        self.tabs.add(self.task_page, text="任务首页")
        self.tabs.add(self.history_page, text="运行记录")
        self._build_tasks()
        self._build_history()

    def _build_tasks(self) -> None:
        head = ttk.Frame(self.task_page)
        head.pack(fill="x", pady=(0, 8))
        title = ttk.Frame(head)
        title.pack(side="left")
        ttk.Label(title, text="本次扫描", style="Heading.TLabel").pack(anchor="w")
        ttk.Label(title, textvariable=self.scan_text, style="Hint.TLabel").pack(anchor="w")
        self.auto_button = ttk.Button(head, text="整页自动执行", style="Primary.TButton", command=self.automatic)
        self.auto_button.pack(side="right")
        self.scan_button = ttk.Button(head, text="扫描福利页", command=self.scan)
        self.scan_button.pack(side="right", padx=(0, 8))
        self.check_button = ttk.Button(head, text="重新核账", command=self.reconcile)
        self.check_button.pack(side="right", padx=(0, 8))

        self.resume_bar = ttk.Frame(self.task_page, style="Surface.TFrame", padding=(10, 7))
        self.resume_button = ttk.Button(
            self.resume_bar, text="继续上次执行", style="Primary.TButton", command=self.resume,
        )
        self.resume_button.pack(side="right")
        ttk.Label(self.resume_bar, textvariable=self.resume_detail, style="Surface.TLabel",
                  justify="left", wraplength=650).pack(side="left", fill="x", expand=True, padx=(0, 10))

        self.overview = ttk.Frame(self.task_page)
        self.overview.pack(fill="x", pady=(5, 13))
        self.group_buttons = {}
        for index, group in enumerate(TaskGroup):
            self.overview.columnconfigure(index, weight=1, uniform="task-summary")
            button = ttk.Button(
                self.overview, style="Summary.TButton",
                command=lambda selected=group: self._filter_group(selected),
            )
            button.grid(row=0, column=index, sticky="ew", padx=(0, 7 if index < len(TaskGroup) - 1 else 0))
            self.group_buttons[group] = button

        body = ttk.Frame(self.task_page)
        body.pack(fill="both", expand=True)
        sidebar = ttk.Frame(body, padding=(12, 0, 0, 0), width=244)
        sidebar.pack(side="right", fill="y")
        sidebar.pack_propagate(False)
        list_area = ttk.Frame(body)
        list_area.pack(side="left", fill="both", expand=True)

        tools = ttk.Frame(list_area)
        tools.pack(fill="x", pady=(0, 8))
        self.filters = ttk.Combobox(
            tools, textvariable=self.task_filter, state="readonly", width=12,
            values=(ALL_TASKS, *(group.value for group in TaskGroup), *(status.value for status in TaskStatus)),
        )
        self.filters.pack(side="left", padx=(0, 8))
        self.filters.bind("<<ComboboxSelected>>", lambda _event: self._render_tasks())
        self.select_button = ttk.Button(tools, text="一键选择直领", command=self.select_all_ready)
        self.select_button.pack(side="left", padx=(0, 6))
        self.select_all_button = ttk.Button(tools, text="全选可执行", command=self.select_all_executable)
        self.select_all_button.pack(side="left", padx=(0, 6))
        self.clear_button = ttk.Button(tools, text="清空选择", command=self.clear_selection)
        self.clear_button.pack(side="left")

        self.task_tree = self._tree(
            list_area, (
                ("mark", "选择", 42), ("task", "活动", 145), ("mode", "本轮动作", 108),
                ("status", "状态", 78), ("detail", "条件与原因", 224),
            ),
        )
        self.task_tree.tag_configure("ready", foreground="#146044")
        self.task_tree.tag_configure("excluded", foreground="#667387")
        self.task_tree.tag_configure("video", foreground="#84511f")
        self.task_tree.bind("<Button-1>", self._click_task)
        self.task_tree.bind("<space>", self._toggle_focused)
        self._show_selected_details(list_area, self.task_tree)
        self.plan_panel = ttk.Frame(sidebar, style="Surface.TFrame", padding=14)
        self.plan_panel.pack(fill="x")
        ttk.Label(self.plan_panel, text="本轮计划", style="SurfaceHeading.TLabel").pack(anchor="w")
        ttk.Label(self.plan_panel, textvariable=self.selection_text, style="Surface.TLabel").pack(anchor="w", pady=(7, 11))
        self.run_button = ttk.Button(self.plan_panel, text="执行已选", style="Primary.TButton", command=self.execute)
        self.run_button.pack(side="bottom", fill="x", pady=(14, 0))
        ttk.Label(self.plan_panel, textvariable=self.plan_text, style="Surface.TLabel",
                  justify="left", wraplength=196).pack(fill="x", anchor="w")
        self._build_progress(sidebar)
        self._render_overview()

    def _build_progress(self, sidebar) -> None:
        self.progress_panel = ttk.Frame(sidebar, style="Surface.TFrame", padding=14)
        panel = self.progress_panel
        ttk.Label(panel, text="执行进度", style="SurfaceHeading.TLabel").pack(anchor="w")
        ttk.Label(panel, textvariable=self.progress_phase, style="Surface.TLabel").pack(anchor="w", pady=(10, 4))
        ttk.Label(panel, textvariable=self.progress_step, style="SurfaceHeading.TLabel",
                  justify="left", wraplength=196).pack(fill="x")
        self.progress_bar = ttk.Progressbar(panel, style="Run.Horizontal.TProgressbar", mode="determinate")
        self.progress_bar.pack(fill="x", pady=(14, 6))
        ttk.Label(panel, textvariable=self.progress_position, style="Surface.TLabel").pack(anchor="w")
        ttk.Label(panel, textvariable=self.progress_elapsed, style="Surface.TLabel",
                  justify="left", wraplength=196).pack(fill="x", pady=(5, 12))
        ttk.Separator(panel).pack(fill="x", pady=(0, 11))
        ttk.Label(panel, textvariable=self.progress_receipts, style="SurfaceTotal.TLabel",
                  justify="left", wraplength=196).pack(fill="x")
        self.view_execution_button = ttk.Button(panel, text="查看本轮记录", command=self._view_execution)
        self.view_execution_button.pack(side="bottom", fill="x", pady=(12, 0))
        ttk.Label(panel, textvariable=self.progress_detail, style="Surface.TLabel",
                  justify="left", wraplength=196).pack(fill="x", pady=(8, 0))

    def _filter_group(self, group: TaskGroup) -> None:
        active = self.task_filter.get()
        self.task_filter.set(ALL_TASKS if active == group.value else group.value)
        self._render_tasks()

    def _render_overview(self) -> None:
        groups = Counter(row.group for row in self.snapshot.rows if row.visible) if self.snapshot else {}
        for group, button in self.group_buttons.items():
            count = f"{groups.get(group, 0)} 项" if self.snapshot else "—"
            button.configure(text=f"{group.value}  {count}")
            button.state(["selected"] if self.task_filter.get() == group.value else ["!selected"])
            show_button(button, self.snapshot is not None)

    def _build_history(self) -> None:
        ttk.Label(self.history_page, text="运行记录", style="Heading.TLabel").pack(anchor="w", pady=(0, 8))
        self.runs_tree = self._tree(
            self.history_page, (("time", "开始时间", 150), ("kind", "类型", 55), ("device", "设备", 260), ("amount", "实际到账", 95)),
            height=5, expand=False,
        )
        self.runs_tree.bind("<<TreeviewSelect>>", self._show_run)
        ttk.Label(self.history_page, textvariable=self.history_message, style="Hint.TLabel", wraplength=780).pack(
            anchor="w", pady=(8, 8)
        )
        history_tabs = ttk.Notebook(self.history_page)
        history_tabs.pack(fill="both", expand=True)
        receipts = ttk.Frame(history_tabs, padding=6)
        summary = ttk.Frame(history_tabs, padding=6)
        history_tabs.add(receipts, text="执行和核账")
        history_tabs.add(summary, text="全量任务说明")
        self.results_tree = self._tree(
            receipts, (("task", "活动", 150), ("status", "结果", 95), ("coins", "金币", 70), ("detail", "核账或暂停说明", 310)),
        )
        self.summary_tree = self._tree(
            summary, (("task", "活动", 150), ("status", "状态", 95), ("detail", "本轮剩余或跳过原因", 450)),
        )
        self._show_selected_details(summary, self.summary_tree)

    @staticmethod
    def _show_selected_details(parent, tree) -> None:
        detail = ttk.Label(parent, justify="left", style="Hint.TLabel")
        detail.pack(side="bottom", before=tree.master, fill="x", pady=(6, 0))
        detail.bind("<Configure>", lambda event: detail.configure(wraplength=event.width))

        def update(_event):
            selected = tree.selection()
            detail.configure(text=tree.set(selected[0], "detail") if selected else "")

        tree.bind("<<TreeviewSelect>>", update)

    @staticmethod
    def _tree(parent, columns, *, height=11, expand=True) -> ttk.Treeview:
        area = ttk.Frame(parent)
        area.pack(fill="both", expand=expand)
        tree = ttk.Treeview(area, show="headings", selectmode="browse", columns=[item[0] for item in columns], height=height)
        for index, (name, label, width) in enumerate(columns):
            tree.heading(name, text=label)
            tree.column(name, width=width, minwidth=min(70, width), stretch=index in {1, len(columns) - 1})
        scrollbar = ttk.Scrollbar(area, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)
        tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        return tree

    def _start(self, message, operation, on_done, on_error=None, *, can_stop=False) -> None:
        if self.busy:
            return
        self.busy = True
        self.can_stop = can_stop
        self.stop.clear()
        self.status.set(message)
        self._controls()

        def worker():
            try:
                self.messages.put(("done", on_done, operation()))
            except Exception as error:
                self.messages.put(("error", on_error, str(error)))

        Thread(target=worker, name="fanqie-operation").start()

    def _drain(self) -> None:
        while True:
            try:
                kind, callback, value = self.messages.get_nowait()
            except Empty:
                break
            if kind == "progress":
                if not self.stop.is_set():
                    self.status.set(value)
                continue
            if kind == "execution":
                self._show_execution_progress(value)
                continue
            self.busy = False
            if callback is not None:
                callback(value)
            elif kind == "error":
                self.status.set(value)
                if not self.closing:
                    messagebox.showerror("操作未完成", value, parent=self.root)
            if self.closing:
                self.root.destroy()
                return
            self._controls()
        if self.execution_started is not None and self.busy:
            self._show_execution_time()
        self.root.after(90, self._drain)

    def _controls(self) -> None:
        unlocked = not self.busy
        has_device = bool(self.device and self.device.available)
        resumable = self._resume_candidate()
        available_plan = unlocked and not resumable and bool(self.snapshot and not self.snapshot.pending_count)
        if resumable:
            self.resume_bar.pack(fill="x", pady=(0, 5), before=self.overview)
            completed = resumable.cursor
            title = resumable.next_step_title
            hint = "" if has_device else " · 连接并解锁手机后可继续"
            self.resume_detail.set(f"上次停在 {title} · 已处理 {completed} 步 · 已核账 {resumable.confirmed_coins} 金币{hint}")
        else:
            self.resume_bar.pack_forget()
        show_button(self.resume_button, unlocked and has_device and resumable is not None)
        self.device_box.configure(state="readonly" if unlocked and self.devices else "disabled")
        show_button(self.usb_button, unlocked)
        show_button(self.refresh_button, unlocked)
        show_button(self.wireless_button, unlocked)
        show_button(self.scan_button, unlocked and has_device)
        show_button(self.auto_button, unlocked and has_device and not resumable)
        show_button(self.check_button, unlocked and has_device)
        show_button(self.select_button, available_plan and bool(self.snapshot.ready_ids))
        show_button(self.select_all_button, available_plan and bool(self.snapshot.selectable_ids))
        show_button(self.clear_button, unlocked and bool(self.selected))
        show_button(self.run_button, available_plan and bool(self.selected))
        show_button(self.stop_button, self.busy and self.can_stop and not self.stop.is_set())
        self.run_button.configure(text=f"执行 {len(self.selected)} 项" if self.selected else "执行已选")

    def _resume_candidate(self) -> RunRecord | None:
        runs = sorted((run for run in self.runs.values() if run.resumable),
                      key=lambda run: run.started_at, reverse=True)
        if not self.device or not self.device.available:
            return runs[0] if runs else None
        same_device = next((run for run in runs if run.device_identity == self.device.serial or
                            run.device_label == self.device.label), None)
        if same_device is None and self.device.transport == "无线" and len(runs) == 1:
            return runs[0]
        return same_device

    def refresh_devices(self) -> None:
        def check():
            links = self.connections or AdbConnections(self.adb)
            return links, links.devices()
        self._start("正在查找安卓设备…", check, self._apply_devices)

    def _apply_devices(self, answer) -> None:
        self.connections, devices = answer
        if self.engine is None:
            self.engine = DesktopTasks(self.connections.executable, self.history)
        old = self.device.serial if self.device else None
        self.devices = {device.label: device for device in devices}
        selected = next((device for device in devices if device.serial == old), None)
        if selected is None and len(devices) == 1:
            selected = devices[0]
        self.device_box.configure(values=list(self.devices))
        self.device_choice.set(selected.label if selected else "")
        self._set_device(selected)
        if selected:
            self.status.set(selected.state_label)
        elif devices:
            self.status.set("发现多台设备，请选择要操作的手机。")
        else:
            self.status.set("未检测到设备。可以用 USB 连接，或打开无线配对。")

    def _device_changed(self, _event=None) -> None:
        self._set_device(self.devices.get(self.device_choice.get()))

    def _set_device(self, device: AdbConnection | None) -> None:
        if self.device != device:
            self._reset_execution_view()
            self._invalidate_scan()
        self.device = device
        self.device_status.set(device.state_label if device else "请选择设备")
        self._controls()

    def _invalidate_scan(self) -> None:
        self.snapshot = None
        self.selected.clear()
        self.task_filter.set(ALL_TASKS)
        self.scan_text.set("扫描后显示当前任务状态")
        self._render_tasks()

    def usb_help(self) -> None:
        messagebox.showinfo(
            "USB 连接",
            "1. 用支持数据传输的 USB 线连接手机。\n2. 在开发者选项中打开 USB 调试。\n"
            "3. 解锁手机，并允许这台电脑调试。\n4. 回到这里点击「刷新设备」。\n"
            "如需登录番茄小说，请在手机里完成。",
            parent=self.root,
        )

    def show_wireless(self) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title("无线配对")
        dialog.transient(self.root)
        dialog.resizable(False, False)
        form = ttk.Frame(dialog, padding=15)
        form.pack(fill="both", expand=True)
        ttk.Label(
            form, text="让电脑与手机连到同一网络。在手机打开「开发者选项 → 无线调试」。",
            wraplength=355,
        ).pack(anchor="w", pady=(0, 10))

        def field(label: str, *, hidden=False) -> tk.StringVar:
            value = tk.StringVar()
            ttk.Label(form, text=label).pack(anchor="w")
            ttk.Entry(form, textvariable=value, show="*" if hidden else "", width=34).pack(fill="x", pady=(2, 7))
            return value

        pairing_address = field("配对窗口的 IP 和端口（已配对可留空）")
        pairing_code = field("六位配对码（已配对可留空）", hidden=True)
        connection_address = field("无线调试主页的 IP 和端口")
        note = ttk.Label(form, style="Hint.TLabel", wraplength=355)
        note.pack(fill="x")

        def begin():
            pair_to, code, connect_to = pairing_address.get().strip(), pairing_code.get().strip(), connection_address.get().strip()
            show_button(connect_button, False)
            note.configure(text="正在连接…")

            def connect():
                links = self.connections or AdbConnections(self.adb)
                if pair_to or code:
                    links.pair(pair_to, code)
                links.connect(connect_to)
                return links, links.devices()

            def connected(answer):
                pairing_code.set("")
                dialog.destroy()
                self._apply_devices(answer)

            def failed(error):
                pairing_code.set("")
                note.configure(text=error)
                self.status.set(error)
                show_button(connect_button, True)

            self._start("正在连接无线设备…", connect, connected, failed)

        connect_button = ttk.Button(form, text="连接", style="Primary.TButton", command=begin)
        connect_button.pack(anchor="e", pady=(8, 0))
        dialog.protocol("WM_DELETE_WINDOW", lambda: dialog.destroy() if not self.busy else None)
        dialog.grab_set()

    def scan(self) -> None:
        if self.busy:
            return
        self._reset_execution_view()
        self._invalidate_scan()
        device = self.device
        if device and self.engine:
            self._start("正在读取番茄福利页…", lambda: self.engine.scan(device.serial), self._scanned)

    def _scanned(self, snapshot: ScanSnapshot, *, announce: bool = True) -> None:
        self.snapshot = snapshot
        if announce:
            self.task_filter.set(ALL_TASKS)
        coverage = "已扫到页底" if snapshot.reached_footer else "本次仅识别到部分页面"
        seen = sum(row.status != TaskStatus.UNSEEN for row in snapshot.rows)
        self.scan_text.set(f"{snapshot.scanned_at[11:19]} · {coverage} · {seen}/{len(snapshot.rows)} 项已识别")
        if announce and snapshot.pending_count:
            self.status.set(f"有 {snapshot.pending_count} 笔待核账，已暂停领取。")
        elif announce:
            self.status.set(
                f"扫描完成，{len(snapshot.ready_ids)} 项可直领，{len(snapshot.selectable_ids)} 项可执行。"
            )
        self._render_tasks()

    def clear_selection(self) -> None:
        self.selected.clear()
        self._render_tasks()

    def select_all_ready(self) -> None:
        if not self.busy and self.snapshot and not self.snapshot.pending_count:
            self.selected = set(self.snapshot.ready_ids)
            self._render_tasks()

    def select_all_executable(self) -> None:
        if not self.busy and self.snapshot and not self.snapshot.pending_count:
            self.selected = set(self.snapshot.selectable_ids)
            self._render_tasks()

    def _click_task(self, event):
        if self.task_tree.identify_column(event.x) == "#1":
            row = self.task_tree.identify_row(event.y)
            if row:
                self.task_tree.focus(row)
                self.task_tree.focus_set()
                self._toggle_task(row)
            return "break"

    def _toggle_focused(self, _event):
        self._toggle_task(self.task_tree.focus())
        return "break"

    def _toggle_task(self, task_id: str) -> None:
        if self.busy or not self.snapshot or self.snapshot.pending_count or task_id not in self.snapshot.selectable_ids:
            return
        if task_id in self.selected:
            self.selected.remove(task_id)
        else:
            self.selected.add(task_id)
        self._render_tasks()

    def _render_tasks(self) -> None:
        tree = self.task_tree
        focus = tree.focus()
        scroll = tree.yview()[0]
        tree.delete(*tree.get_children())
        filtered = self.task_filter.get()
        group = next((member for member in TaskGroup if member.value == filtered), None)
        rows = self.snapshot.rows if self.snapshot else ()
        for row in rows:
            if filtered == ALL_TASKS and row.status == TaskStatus.UNSEEN:
                continue
            if group is not None and (not row.visible or row.group != group):
                continue
            if group is None and filtered != ALL_TASKS and row.status.value != filtered:
                continue
            mark = "☑" if row.task_id in self.selected else "☐" if row.selectable else "—"
            tree.insert(
                "", "end", iid=row.task_id, tags=(row.status.name.lower(),),
                values=(mark, row.title, row.action_label, row.status.value, row.detail),
            )
        tree.yview_moveto(scroll)
        if focus and tree.exists(focus):
            tree.focus(focus)
            tree.selection_set(focus)
        chosen = self.snapshot.plan(self.selected) if self.selected else ()
        estimate = sum(row.estimated_seconds or 0 for row in chosen)
        self.selection_text.set(f"已选 {len(chosen)} 项" + (f" · 计时约 {estimate} 秒" if estimate else ""))
        lines = []
        for row in chosen[:6]:
            fields = [row.title]
            if row.expected_coins is not None:
                fields.append(f"{row.expected_coins} 金币")
            if row.estimated_seconds is not None or row.status != TaskStatus.READY:
                fields.append(row.action_label)
            lines.append(" · ".join(fields))
        if len(chosen) > 6:
            lines.append(f"另有 {len(chosen) - 6} 项已选")
        summary = "\n".join(lines)
        self.plan_text.set(summary or "从本次扫描中选择可执行任务。")
        self._render_overview()
        self._controls()

    def execute(self) -> None:
        snapshot, selected, device = self.snapshot, set(self.selected), self.device
        if self.busy or self._resume_candidate() or not snapshot or not selected or not device or not self.engine:
            return

        self._begin_execution()
        self._start(
            "正在准备执行…",
            lambda: self.engine.execute(
                snapshot, selected, device.label, self.stop.is_set, self._report_progress, on_update=self._report_execution,
            ),
            self._finished, self._execution_error, can_stop=True,
        )

    def automatic(self) -> None:
        device = self.device
        if not self.busy and not self._resume_candidate() and device and self.engine:
            self._invalidate_scan()
            self._begin_execution()
            self._start(
                "正在准备整页执行…",
                lambda: self.engine.automatic(
                    device.serial, device.label, self.stop.is_set, self._report_progress, on_update=self._report_execution,
                ),
                self._finished, self._execution_error, can_stop=True,
            )

    def resume(self) -> None:
        self._resume_run(reconcile_only=False)

    def _resume_run(self, *, reconcile_only: bool) -> None:
        run, device = self._resume_candidate(), self.device
        if self.busy or not run or not device or not device.available or not self.engine:
            return
        self._invalidate_scan()
        self._begin_execution()
        self._start(
            "正在核对上次的待到账记录…" if reconcile_only else "正在恢复上次执行…",
            lambda: self.engine.resume(
                run.run_id, device.serial, self.stop.is_set, self._report_progress, on_update=self._report_execution,
                reconcile_only=reconcile_only,
            ),
            self._finished, self._execution_error, can_stop=True,
        )

    def _report_progress(self, message: str) -> None:
        self.messages.put(("progress", None, message))

    def _report_execution(self, update: ExecutionProgress) -> None:
        self.messages.put(("execution", None, update))

    def _begin_execution(self) -> None:
        self.tabs.select(self.task_page)
        self.plan_panel.pack_forget()
        self.progress_panel.pack(fill="x")
        self.last_execution_id = None
        self.stop.clear()
        self.execution_started = monotonic()
        self._show_execution_progress(ExecutionProgress("准备执行"))

    def _reset_execution_view(self) -> None:
        self.progress_bar.stop()
        self.progress_panel.pack_forget()
        self.plan_panel.pack(fill="x")
        self.execution_started = None
        self.execution_estimate = None
        self.last_execution_id = None

    def _show_execution_progress(self, update: ExecutionProgress) -> None:
        if update.snapshot is not None:
            self._scanned(update.snapshot, announce=False)
        if not self.stop.is_set() or self.execution_started is None:
            prefix = f"第 {update.round_number} 轮 · " if update.round_number else ""
            self.progress_phase.set(prefix + update.phase)
        self.progress_step.set(update.step.title if update.step else "")
        self.execution_estimate = update.step.estimated_seconds if update.step else None
        self._show_execution_time()
        self.progress_bar.stop()
        if update.total:
            self.progress_bar.configure(mode="determinate", maximum=update.total, value=update.processed)
            self.progress_position.set(f"已处理 {update.processed} / {update.total} 步")
        else:
            self.progress_bar.configure(mode="indeterminate", value=0)
            if update.total is None:
                self.progress_bar.start(35)
            self.progress_position.set("正在确认可执行项" if update.total is None else "本轮无新增步骤")
        self._show_execution_receipts(update.confirmed_coins, update.pending_count)
        self.progress_detail.set(update.latest_result)
        show_button(self.view_execution_button, False)

    def _show_execution_time(self) -> None:
        elapsed = int(monotonic() - self.execution_started) if self.execution_started is not None else 0
        minutes, seconds = divmod(elapsed, 60)
        text = f"已用时 {minutes:02d}:{seconds:02d}"
        if self.execution_estimate is not None:
            text += f" · 本项计时约 {self.execution_estimate} 秒"
        self.progress_elapsed.set(text)

    def _show_execution_receipts(self, coins: int, pending: int) -> None:
        self.progress_receipts.set(f"已核账 {coins} 金币 · 待核账 {pending} 笔")

    def _view_execution(self) -> None:
        if self.last_execution_id in self.runs:
            self.runs_tree.selection_set(self.last_execution_id)
            self._show_run()
            self.tabs.select(self.history_page)

    def reconcile(self) -> None:
        if self._resume_candidate() is not None:
            self._resume_run(reconcile_only=True)
            return
        device = self.device
        if device and self.engine:
            self._start(
                "正在读取官方金币明细…",
                lambda: self.engine.reconcile(device.serial, device.label),
                self._finished, self._execution_error,
            )

    def _execution_error(self, error: str) -> None:
        self._invalidate_scan()
        self.status.set(error)
        if self.execution_started is not None:
            self.progress_bar.stop()
            self.execution_estimate = None
            self._show_execution_time()
            self.execution_started = None
            self.progress_phase.set("执行暂停")
            self.progress_step.set("")
            self.progress_position.set("")
            self.progress_detail.set(error)
        if not self.closing:
            messagebox.showerror("操作未完成", error, parent=self.root)

    def request_stop(self) -> None:
        self.stop.set()
        self.status.set("当前任务完成核验后，将停止后续任务。")
        if self.execution_started is not None:
            self.progress_phase.set("正在停止后续任务")
        self._controls()

    def close(self) -> None:
        if self.busy:
            self.closing = True
            self.stop.set()
            self.status.set("当前步骤核验并保存后关闭窗口…")
        else:
            self.root.destroy()

    def _finished(self, run: RunRecord) -> None:
        self._invalidate_scan()
        self.runs[run.run_id] = run
        self._render_history()
        self.runs_tree.selection_set(run.run_id)
        self._show_run()
        if self.execution_started is not None:
            self.progress_bar.stop()
            self.execution_estimate = None
            self._show_execution_time()
            self.execution_started = None
            self.last_execution_id = run.run_id
            self.progress_phase.set({"stopped": "已停止", "paused": "执行暂停"}.get(run.status, "本轮结束"))
            self.progress_step.set("")
            if run.resumable:
                self.progress_position.set(f"已处理 {run.cursor} / {len(run.plan_steps)} 步")
            else:
                processed = sum(not result.previous and result.status != "not_attempted" for result in run.results)
                self.progress_position.set(f"共处理 {processed} 步")
            self._show_execution_receipts(run.confirmed_coins, run.pending_count)
            self.progress_detail.set(run.message)
            show_button(self.view_execution_button, True)
        else:
            self.tabs.select(self.history_page)
        self.status.set(run.message or "已保存运行结果。")

    def _render_history(self) -> None:
        self.runs_tree.delete(*self.runs_tree.get_children())
        for run in sorted(self.runs.values(), key=lambda record: record.started_at, reverse=True):
            actual = f"+{run.confirmed_coins}" if run.confirmed_coins else "—"
            self.runs_tree.insert(
                "", "end", iid=run.run_id,
                values=(run.started_at[:19].replace("T", " "), run.kind, run.device_label, actual),
            )

    def _show_run(self, _event=None) -> None:
        chosen = self.runs_tree.selection()
        if not chosen:
            return
        run = self.runs[chosen[0]]
        self.results_tree.delete(*self.results_tree.get_children())
        for row in run.results:
            result = RESULT_LABELS.get(row.status, row.status)
            if row.previous:
                result = f"旧回执 · {result}"
            self.results_tree.insert(
                "", "end", values=(row.task, result,
                                   "+" + str(row.coins) if row.coins is not None else "—", row.detail)
            )
        self.summary_tree.delete(*self.summary_tree.get_children())
        for row in run.task_summary:
            self.summary_tree.insert("", "end", values=(row.task, row.status, row.detail))
        message = f"实际到账 {run.confirmed_coins} 金币 · 待核账 {run.pending_count} 笔"
        if run.scans:
            message += f" · 扫描 {run.scans} 轮"
        if run.message:
            message += f" · {run.message}"
        if run.ended_at is None:
            message += " · 上次执行中断"
        if run.resumable:
            message += f" · 可从「{run.next_step_title}」继续"
        self.history_message.set(message)


def main() -> None:
    parser = argparse.ArgumentParser(description="番茄福利助手 Windows 首版")
    parser.add_argument("--adb", help="可选的 adb.exe 路径")
    args = parser.parse_args()
    root = tk.Tk()
    FanqieWindow(root, args.adb)
    root.mainloop()


if __name__ == "__main__":
    main()
