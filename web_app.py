"""Local browser interface for the episode duration reporter."""

from __future__ import annotations

import argparse
import json
import logging
import os
import secrets
import subprocess
import sys
import webbrowser
from collections import defaultdict
from dataclasses import asdict, dataclass, fields, replace
from datetime import date, datetime
from decimal import Decimal
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock, Thread

from reporter import (
    TIME_HEADERS, SCENE_TYPES, scene_type, ZERO, ScanResult, Settings, format_duration, load_settings, make_duration_reader,
    make_sheets, save_settings, scan, settings_file,
)

ASSETS = Path(__file__).resolve().with_name("web")
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}
PREVIEW_LIMIT = 500
TREND_DAYS = 8
DOWNLOAD_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def preview(result: ScanResult) -> dict:
    included = result.included
    daily_seconds = defaultdict(Decimal)
    parts = [ZERO] * len(SCENE_TYPES)
    scenes = defaultdict(dict)
    for episode in included:
        scene, index = scene_type(episode.task)
        parts[index] += episode.seconds
        seconds, latest = scenes[scene].get(index, (ZERO, ""))
        scenes[scene][index] = (seconds + episode.seconds, max(latest, episode.day))
        daily_seconds[episode.day] += episode.seconds
    recent_days = sorted(daily_seconds.items())[-TREND_DAYS:]

    def display(name, value):
        if name in TIME_HEADERS and value is not None:
            return format_duration(value * Decimal(86400))
        if isinstance(value, Decimal):
            return f"{value:.3f}"
        return value

    return {
        "scope": result.scope,
        "episodes": len(result.episodes),
        "tasks": len(result.tasks),
        "included": len(included),
        "issues": len(result.issues),
        "duration": format_duration(sum((row.seconds for row in included), ZERO)),
        "scannedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "firstDay": min(daily_seconds, default=""),
        "sceneDistribution": [
            {"name": scene, "parts": [
                {"index": index, "seconds": float(seconds), "latest": latest,
                 "duration": format_duration(seconds)}
                for index, (seconds, latest) in sorted(groups.items())
            ], "duration": format_duration(sum((v[0] for v in groups.values()), ZERO))}
            for scene, groups in sorted(scenes.items())
        ],
        "sceneParts": [
            {"name": name, "seconds": float(seconds), "duration": format_duration(seconds)}
            for name, seconds in zip(SCENE_TYPES, parts)
        ],
        "trend": [
            {"day": day, "seconds": float(seconds), "duration": format_duration(seconds)}
            for day, seconds in recent_days
        ],
        "sheets": [
            {
                "name": sheet.name, "headers": sheet.headers, "count": len(sheet.rows),
                "rows": [
                    [display(name, value) for name, value in zip(sheet.headers, row)]
                    for row in sheet.rows[:PREVIEW_LIMIT]
                ],
            }
            for sheet in make_sheets(result)
        ],
    }


@dataclass
class ScanJob:
    id: str
    state: str = "running"
    done: int = 0
    total: int = 0
    result: ScanResult | None = None
    report: dict | None = None
    message: str = ""


class ReporterServer(ThreadingHTTPServer):
    def __init__(self, port: int):
        self.token = secrets.token_urlsafe(32)
        self.state_lock = Lock()
        self.picker_lock = Lock()
        self.job: ScanJob | None = None
        self.settings_path = settings_file()
        self.settings_warning = ""
        try:
            self.settings = load_settings(self.settings_path)
        except (OSError, ValueError):
            self.settings = Settings()
            self.settings_warning = "设置文件读取失败，已加载初始设置。"
        super().__init__(("127.0.0.1", port), ReporterHandler)
        self.host = f"127.0.0.1:{self.server_port}"

    def start_scan(self, values: dict) -> ScanJob:
        with self.state_lock:
            if self.job and self.job.state == "running":
                raise BlockingIOError("有一项扫描正在进行，请稍候。")
            keys = {field.name for field in fields(Settings)} - {"output_folder"}
            if values.keys() != keys or not all(isinstance(value, str) for value in values.values()):
                raise ValueError("扫描设置不完整，请刷新页面后再试。")
            settings = replace(self.settings, **{key: value.strip() for key, value in values.items()})
            settings.validate()
            reader = make_duration_reader()
            self.settings = settings
            job = ScanJob(secrets.token_urlsafe(12))
            self.job = job

        def progress(done: int, total: int) -> None:
            with self.state_lock:
                job.done, job.total = done, total

        def run() -> None:
            warning = ""
            try:
                save_settings(self.settings_path, settings)
            except OSError:
                warning = "本次扫描可用，但无法保存扫描设置。"
            try:
                result = scan(settings, reader, progress)
                report = preview(result)
            except Exception as error:
                with self.state_lock:
                    job.state, job.message = "error", str(error)
                return
            with self.state_lock:
                job.result, job.report = result, report
                job.state, job.message = "ready", warning

        Thread(target=run, daemon=True).start()
        return job

    def pick_folder(self, initial: str) -> str:
        if not self.picker_lock.acquire(blocking=False):
            raise BlockingIOError("文件夹选择窗口已打开。")
        try:
            response = subprocess.run(
                [sys.executable, __file__, f"--pick-folder={initial}"],
                capture_output=True, text=True, encoding="utf-8", timeout=300, check=False,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            if response.returncode == 0:
                return json.loads(response.stdout)
        except subprocess.TimeoutExpired as exc:
            raise ValueError("选择文件夹超时，可以直接粘贴路径。") from exc
        finally:
            self.picker_lock.release()
        raise ValueError("无法打开系统文件夹窗口，请直接粘贴路径。")


class ReporterHandler(BaseHTTPRequestHandler):
    server: ReporterServer

    def log_message(self, *_args):
        pass

    def content(self, status, mime, body, **headers):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; base-uri 'none'; frame-ancestors 'none'")
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, data):
        self.content(status, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def payload(self) -> dict:
        if self.headers.get_content_type() != "application/json":
            raise ValueError("请求需要 JSON 数据。")
        size = int(self.headers.get("Content-Length", "0"))
        if not 0 < size <= 64 * 1024:
            raise ValueError("请求数据大小无效。")
        data = json.loads(self.rfile.read(size))
        if not isinstance(data, dict):
            raise ValueError("请求数据格式无效。")
        return data

    def do_GET(self):
        self.dispatch()

    def do_POST(self):
        self.dispatch()

    def dispatch(self):
        try:
            if self.headers.get("Host") != self.server.host:
                self.send_json(HTTPStatus.FORBIDDEN, {"error": "请通过本机启动地址访问。"})
            elif self.command == "GET" and self.path in STATIC:
                filename, mime = STATIC[self.path]
                body = (ASSETS / filename).read_bytes()
                if self.path == "/":
                    body = body.replace(b"__REPORTER_TOKEN__", self.server.token.encode("ascii"))
                self.content(HTTPStatus.OK, mime, body)
            elif not secrets.compare_digest(
                self.headers.get("X-Reporter-Token", "").encode("utf-8"), self.server.token.encode("ascii"),
            ):
                self.send_json(HTTPStatus.FORBIDDEN, {"error": "请刷新本机页面后再试。"})
            else:
                self.dispatch_api()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except BlockingIOError as error:
            self.send_json(HTTPStatus.CONFLICT, {"error": str(error)})
        except (ValueError, OSError) as error:
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
        except Exception:
            logging.exception("Reporter request failed")
            self.send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "操作失败，请查看启动窗口中的错误信息。"})

    def dispatch_api(self):
        if self.command == "POST" and self.path == "/api/scan":
            job = self.server.start_scan(self.payload())
            self.send_json(HTTPStatus.ACCEPTED, {"id": job.id})
        elif self.command == "POST" and self.path == "/api/folder":
            initial = self.payload().get("initial", "")
            if not isinstance(initial, str):
                raise ValueError("文件夹路径必须是文字。")
            self.send_json(HTTPStatus.OK, {"path": self.server.pick_folder(initial)})
        elif self.command == "GET" and self.path == "/api/settings":
            with self.server.state_lock:
                current = self.server.job
                data = {
                    "settings": asdict(self.server.settings),
                    "job": current.id if current and current.state != "error" else None,
                    "message": self.server.settings_warning,
                }
            self.send_json(HTTPStatus.OK, data)
        elif self.command == "GET" and self.path.startswith("/api/scan/"):
            job_id, _, operation = self.path.removeprefix("/api/scan/").partition("/")
            self.send_scan(job_id, operation)
        else:
            self.send_json(HTTPStatus.NOT_FOUND, {"error": "未找到此页面。"})

    def send_scan(self, job_id: str, operation: str):
        with self.server.state_lock:
            job = self.server.job
            if job is None or job.id != job_id:
                data, result = None, None
            else:
                data = {
                    "state": job.state, "done": job.done, "total": job.total,
                    "report": job.report, "message": job.message,
                }
                result = job.result
        if data and not operation:
            self.send_json(HTTPStatus.OK, data)
        elif result and operation == "report":
            from workbook import export_workbook

            filename = f"episode-duration-report_{date.today().isoformat()}.xlsx"
            with TemporaryDirectory(prefix="episode-duration-report-") as folder:
                destination = Path(folder) / filename
                export_workbook(result, destination)
                body = destination.read_bytes()
            self.content(HTTPStatus.OK, DOWNLOAD_TYPE, body, **{
                "Content-Disposition": f'attachment; filename="{filename}"',
            })
        else:
            self.send_json(HTTPStatus.NOT_FOUND, {"error": "没有可用的扫描结果，请重新扫描。"})


def choose_folder(initial: str) -> None:
    import tkinter as tk
    from tkinter import filedialog

    directory = Path(initial.strip().strip('"')).expanduser() if initial.strip() else Path.home()
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        chosen = filedialog.askdirectory(
            parent=root, initialdir=str(directory if directory.is_dir() else Path.home()),
            mustexist=True, title="选择要扫描的数据目录",
        )
    finally:
        root.destroy()
    print(json.dumps(chosen))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-browser", action="store_true", help="Start without opening the browser.")
    parser.add_argument("--port", type=int, default=0, help="Loopback port, 0 chooses a free port.")
    parser.add_argument("--pick-folder", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.pick_folder is not None:
        choose_folder(args.pick_folder)
        return
    with ReporterServer(args.port) as server:
        url = f"http://{server.host}/"
        print(f"Episode Duration Reporter\n{url}\nKeep this window open while using the page. Press Ctrl+C to stop.", flush=True)
        if not args.no_browser:
            Thread(target=webbrowser.open, args=(url,), daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
