"""Local desktop app for episode duration reports."""

from __future__ import annotations

import time
import tkinter as tk
from dataclasses import fields
from datetime import date
from decimal import Decimal
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread
from tkinter import filedialog, font, messagebox, ttk

from reporter import (
    ZERO, ScanResult, Settings, Sheet, format_duration, load_settings, make_duration_reader,
    TIME_HEADERS, make_sheets, save_settings, scan, settings_file,
)

BACKGROUND = "#edf2f7"
PANEL = "#ffffff"
INK = "#17324d"
MUTED = "#51657b"
ACCENT = "#126356"
PREVIEW_LIMIT = 500


class ReporterApp:
    def __init__(self, window: tk.Tk) -> None:
        self.window = window
        self.window.title("数采时长统计工具")
        self.window.geometry("1120x780")
        self.window.minsize(760, 670)
        self.window.configure(bg=BACKGROUND)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.events = SimpleQueue()
        self.busy = False
        self.result: ScanResult | None = None
        self.controls: list[tuple[ttk.Widget, str]] = []
        self.tables: dict[str, tuple[ttk.Treeview, ttk.Label]] = {}
        self.settings_path = settings_file()
        try:
            settings = load_settings(self.settings_path)
            initial_status = "请选择数据根目录或要统计的下级文件夹。"
        except (OSError, ValueError):
            settings = Settings()
            initial_status = "设置文件读取失败，已加载初始设置。"
        self.values = {
            field.name: tk.StringVar(value=getattr(settings, field.name))
            for field in fields(Settings)
        }
        self.status = tk.StringVar(value=initial_status)
        self.setup_style()
        self.build()
        for key, value in self.values.items():
            if key != "output_folder":
                value.trace_add("write", self.settings_changed)
        self.window.after(75, self.poll)

    def setup_style(self) -> None:
        families = set(font.families(self.window))
        family = next(
            (name for name in ("Microsoft YaHei UI", "Noto Sans CJK SC", "DejaVu Sans") if name in families),
            "TkDefaultFont",
        )
        font.nametofont("TkDefaultFont").configure(family=family, size=10)
        font.nametofont("TkTextFont").configure(family=family, size=10)
        self.style = ttk.Style(self.window)
        self.style.theme_use("clam")
        self.style.configure(".", font=(family, 10), foreground=INK)
        self.style.configure("TFrame", background=BACKGROUND)
        self.style.configure("Panel.TFrame", background=PANEL)
        self.style.configure("Header.TFrame", background=INK)
        self.style.configure("Title.TLabel", background=INK, foreground=PANEL, font=(family, 21, "bold"))
        self.style.configure("Subtitle.TLabel", background=INK, foreground="#dde8f1")
        self.style.configure("TLabel", background=BACKGROUND)
        self.style.configure("Panel.TLabel", background=PANEL)
        self.style.configure("Section.TLabel", background=PANEL, font=(family, 11, "bold"))
        self.style.configure("Metric.TLabel", background=PANEL, foreground=INK, font=(family, 17, "bold"))
        self.style.configure("Muted.TLabel", background=PANEL, foreground=MUTED)
        self.style.configure("TButton", padding=(11, 5))
        self.style.configure("Accent.TButton", background=ACCENT, foreground=PANEL, padding=(16, 6))
        self.style.map("Accent.TButton", background=[("disabled", "#aab9bf"), ("active", "#0a4f44")])
        self.style.configure("TEntry", padding=(4, 3))
        self.style.configure("Treeview", rowheight=29, fieldbackground=PANEL, background=PANEL)
        self.style.configure("Treeview.Heading", font=(family, 10, "bold"), padding=5)
        self.style.map("Treeview", background=[("selected", "#d9e9f3")], foreground=[("selected", INK)])
        self.style.configure("TNotebook.Tab", padding=(10, 6))
        self.style.configure("Horizontal.TProgressbar", background=ACCENT)

    def build(self) -> None:
        header = ttk.Frame(self.window, style="Header.TFrame", padding=(22, 13))
        header.pack(fill="x")
        ttk.Label(header, text="数采时长统计工具", style="Title.TLabel").pack(anchor="w")
        ttk.Label(header, text="读取本地采集目录，按日期、任务和采集员统计原始视频时长。",
                  style="Subtitle.TLabel").pack(anchor="w", pady=(2, 0))

        layout = ttk.Frame(self.window, padding=(18, 13))
        layout.pack(fill="both", expand=True)
        inputs = ttk.Frame(layout, style="Panel.TFrame", padding=(14, 9))
        inputs.pack(fill="x")
        inputs.columnconfigure(1, weight=1)
        inputs.columnconfigure(3, weight=1)
        ttk.Label(inputs, text="扫描设置", style="Section.TLabel").grid(row=0, column=0, columnspan=5, sticky="w")
        self.path_input(inputs, 1, "扫描目录", "root")
        self.path_input(inputs, 2, "报表保存位置", "output_folder")
        self.input(inputs, 3, 0, "视频子目录", "raw_folder")
        self.input(inputs, 3, 2, "计时视频", "timing_video")
        self.input(inputs, 4, 0, "同时核对", "required_video")
        ttk.Label(inputs, text="两路视频齐全时，只累计计时视频的时长。", style="Muted.TLabel").grid(
            row=4, column=2, columnspan=3, sticky="w", padx=(8, 0),
        )

        actions = ttk.Frame(layout)
        actions.pack(fill="x", pady=(9, 9))
        self.scan_button = ttk.Button(actions, text="扫描预览", command=self.start_scan, style="Accent.TButton")
        self.scan_button.pack(side="left")
        self.export_button = ttk.Button(actions, text="导出 Excel", command=self.start_export, state="disabled")
        self.export_button.pack(side="left", padx=(8, 0))
        self.progress = ttk.Progressbar(actions, mode="determinate", length=170)
        self.progress.pack(side="right", padx=(8, 1))
        ttk.Label(actions, textvariable=self.status).pack(side="left", padx=(12, 0), fill="x", expand=True)

        metrics = ttk.Frame(layout)
        metrics.pack(fill="x", pady=(0, 9))
        self.metrics = [tk.StringVar(value="—") for _ in range(4)]
        for index, (label, value) in enumerate(zip(
            ("识别到的任务", "计入的 Episode", "异常记录", "原始视频总时长"), self.metrics,
        )):
            metrics.columnconfigure(index, weight=1, uniform="metric")
            panel = ttk.Frame(metrics, style="Panel.TFrame", padding=(12, 7))
            panel.grid(row=0, column=index, sticky="ew", padx=(0, 7) if index < 3 else 0)
            ttk.Label(panel, text=label, style="Muted.TLabel").pack(anchor="w")
            ttk.Label(panel, textvariable=value, style="Metric.TLabel").pack(anchor="w")

        self.tabs = ttk.Notebook(layout)
        self.tabs.pack(fill="both", expand=True)
        empty = ScanResult(Settings(), [], [], [])
        for sheet in make_sheets(empty):
            self.build_table(sheet)

    def path_input(self, parent: ttk.Frame, row: int, label: str, key: str) -> None:
        self.input(parent, row, 0, label, key, span=3)
        button = ttk.Button(parent, text="浏览…", command=lambda: self.choose_directory(key))
        button.grid(row=row, column=4, sticky="ew", padx=(7, 0), pady=3)
        self.controls.append((button, "normal"))

    def input(self, parent: ttk.Frame, row: int, column: int, label: str, key: str, span: int = 1) -> None:
        ttk.Label(parent, text=label, style="Panel.TLabel").grid(row=row, column=column, sticky="w", padx=(0, 8))
        entry = ttk.Entry(parent, textvariable=self.values[key])
        entry.grid(row=row, column=column + 1, columnspan=span, sticky="ew", padx=(0, 5), pady=3)
        self.controls.append((entry, "normal"))

    def choose_directory(self, key: str) -> None:
        current = self.values[key].get()
        initial = current if current and Path(current).is_dir() else str(Path.home())
        selected = filedialog.askdirectory(parent=self.window, initialdir=initial, mustexist=True)
        if selected:
            self.values[key].set(selected)

    def build_table(self, sheet: Sheet) -> None:
        panel = ttk.Frame(self.tabs, style="Panel.TFrame", padding=6)
        panel.rowconfigure(0, weight=1)
        panel.columnconfigure(0, weight=1)
        tree = ttk.Treeview(panel, columns=sheet.headers, show="headings", selectmode="browse")
        vertical = ttk.Scrollbar(panel, orient="vertical", command=tree.yview)
        horizontal = ttk.Scrollbar(panel, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        tree.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        tree.tag_configure("alternate", background="#f0f5f9")
        for name in sheet.headers:
            width = 145
            if name == "任务":
                width = 236
            elif name == "Episode":
                width = 295
            elif "路径" in name or "说明" in name or name == "原因":
                width = 350
            elif name in {"采集员", "计入条数", "状态"}:
                width = 92
            tree.heading(name, text=name)
            tree.column(name, width=width, anchor="w", stretch=False)
        hint = ttk.Label(panel, text="扫描后显示结果。", style="Muted.TLabel")
        hint.grid(row=2, column=0, sticky="w", pady=(3, 0))
        self.tabs.add(panel, text=sheet.name)
        self.tables[sheet.name] = (tree, hint)

    def read_settings(self) -> Settings:
        return Settings(**{key: var.get().strip() for key, var in self.values.items()})

    def persist(self) -> None:
        try:
            save_settings(self.settings_path, self.read_settings())
        except OSError as error:
            messagebox.showwarning("设置未保存", str(error), parent=self.window)

    def settings_changed(self, *_args) -> None:
        if self.result is not None:
            self.result = None
            self.export_button.configure(state="disabled")
            for tree, hint in self.tables.values():
                self.clear_tree(tree)
                hint.configure(text="扫描设置已修改，请重新扫描。")
            for value in self.metrics:
                value.set("—")
            self.status.set("扫描设置已修改，请重新扫描。")

    @staticmethod
    def clear_tree(tree: ttk.Treeview) -> None:
        children = tree.get_children()
        if children:
            tree.delete(*children)

    def set_busy(self, busy: bool) -> None:
        self.busy = busy
        for widget, state in self.controls:
            widget.configure(state="disabled" if busy else state)
        self.scan_button.configure(state="disabled" if busy else "normal")
        self.export_button.configure(state="normal" if self.result is not None and not busy else "disabled")

    def start_scan(self) -> None:
        settings = self.read_settings()
        try:
            settings.validate()
            read_duration = make_duration_reader()
        except (ValueError, OSError) as error:
            messagebox.showerror("无法扫描", str(error), parent=self.window)
            return
        self.persist()
        self.result = None
        for tree, hint in self.tables.values():
            self.clear_tree(tree)
            hint.configure(text="正在读取数据。")
        for value in self.metrics:
            value.set("—")
        self.progress.configure(value=0, maximum=1)
        self.status.set("正在查找 Episode…")
        self.set_busy(True)

        def worker() -> None:
            last_update = 0.0

            def progress(done: int, total: int) -> None:
                nonlocal last_update
                now = time.monotonic()
                if done in {0, total} or now - last_update >= 0.1:
                    self.events.put(("progress", (done, total)))
                    last_update = now

            try:
                result = scan(settings, read_duration, progress)
                self.events.put(("scan", (result, make_sheets(result))))
            except Exception as error:
                self.events.put(("scan_error", str(error)))

        Thread(target=worker, daemon=True).start()

    def start_export(self) -> None:
        result = self.result
        if result is None:
            return
        output = self.values["output_folder"].get()
        initial = output if output and Path(output).is_dir() else str(Path.home())
        destination = filedialog.asksaveasfilename(
            parent=self.window, initialdir=initial, initialfile=f"数采时长统计_{date.today().isoformat()}.xlsx",
            filetypes=[("Excel 工作簿", "*.xlsx")], defaultextension=".xlsx",
        )
        if not destination:
            return
        path = Path(destination)
        self.values["output_folder"].set(str(path.parent))
        self.persist()
        self.set_busy(True)
        self.status.set("正在写入 Excel 报表…")

        def worker() -> None:
            try:
                from workbook import export_workbook

                export_workbook(result, path)
                self.events.put(("export", path))
            except Exception as error:
                self.events.put(("export_error", str(error)))

        Thread(target=worker, daemon=True).start()

    def show_results(self, result: ScanResult, sheets: list[Sheet]) -> None:
        self.result = result
        included = result.included
        total = sum((episode.seconds for episode in included), ZERO)
        for var, value in zip(
            self.metrics, (len(result.tasks), len(included), len(result.issues), format_duration(total)),
        ):
            var.set(str(value))
        for sheet in sheets:
            tree, hint = self.tables[sheet.name]
            for index, row in enumerate(sheet.rows[:PREVIEW_LIMIT]):
                display = []
                for name, value in zip(sheet.headers, row):
                    if value is None:
                        display.append("")
                    elif name in TIME_HEADERS:
                        display.append(format_duration(value * Decimal(86400)))
                    elif isinstance(value, Decimal):
                        display.append(f"{value:.3f}")
                    else:
                        display.append(value)
                tree.insert("", "end", values=display, tags=("alternate",) if index % 2 else ())
            count = len(sheet.rows)
            if count > PREVIEW_LIMIT:
                hint.configure(text=f"预览 {PREVIEW_LIMIT} / {count} 行。Excel 导出全部记录。")
            else:
                hint.configure(text=f"共 {count} 行。")
        self.progress.configure(maximum=1, value=1)
        if result.episodes:
            self.status.set(f"{result.scope} · 识别 {len(result.episodes)} 条 · 计入 {len(included)} 条")
            self.tabs.select(self.tables["Episode 明细"][0].master)
        else:
            self.status.set("未找到 Episode，请查看异常清单。")
            self.tabs.select(self.tables["异常清单"][0].master)
        self.set_busy(False)

    def poll(self) -> None:
        try:
            while True:
                action, payload = self.events.get_nowait()
                if action == "progress":
                    done, total = payload
                    self.progress.configure(maximum=max(total, 1), value=done)
                    self.status.set(f"正在核对视频  {done} / {total}")
                elif action == "scan":
                    self.show_results(*payload)
                elif action == "export":
                    self.set_busy(False)
                    self.status.set("Excel 已导出。")
                    messagebox.showinfo("导出完成", f"报表已保存到：\n{payload}", parent=self.window)
                else:
                    self.set_busy(False)
                    self.status.set("操作未完成。")
                    if action == "scan_error":
                        for _tree, hint in self.tables.values():
                            hint.configure(text="扫描未完成，请检查提示。")
                    messagebox.showerror("操作未完成", payload, parent=self.window)
        except Empty:
            pass
        self.window.after(75, self.poll)

    def close(self) -> None:
        if self.busy and not messagebox.askyesno(
            "退出", "操作仍在进行中，确定退出吗？", parent=self.window,
        ):
            return
        self.persist()
        self.window.destroy()


def main() -> None:
    window = tk.Tk()
    ReporterApp(window)
    window.mainloop()


if __name__ == "__main__":
    main()
