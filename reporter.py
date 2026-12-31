"""Scan one recording tree and build Excel-ready duration reports."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from collections import defaultdict
from dataclasses import dataclass, fields
from datetime import date
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from functools import partial
from pathlib import Path, PureWindowsPath
from typing import Callable

ZERO = Decimal(0)


@dataclass(frozen=True)
class Settings:
    root: str = r"D:\data" if os.name == "nt" else ""
    raw_folder: str = "raw"
    timing_video: str = "left_arm_fisheye.mp4"
    required_video: str = "right_arm_fisheye.mp4"
    output_folder: str = ""

    def validate(self) -> Path:
        root_text = self.root.strip().removeprefix('"').removesuffix('"')
        if not root_text:
            raise ValueError("请选择数据根目录。")
        for label, value in (
            ("视频子目录", self.raw_folder),
            ("计时视频", self.timing_video),
            ("同时核对的视频", self.required_video),
        ):
            name = PureWindowsPath(value)
            if not value or value in {".", ".."} or name.name != value or any(
                char in value for char in '<>:"/\\|?*'
            ):
                raise ValueError(f"{label}请输入一个目录名或文件名。")
        if self.timing_video.casefold() == self.required_video.casefold():
            raise ValueError("计时视频与同时核对的视频须使用不同文件名。")
        root = Path(root_text).expanduser()
        if root.is_file():
            raise ValueError("请选择视频所在的文件夹，或选择上一级采集目录。")
        if not root.is_dir():
            raise ValueError(f"数据根目录不存在或不可访问：{root}")
        return root.resolve()


def settings_file() -> Path:
    base = os.environ.get("APPDATA") if os.name == "nt" else os.environ.get("XDG_CONFIG_HOME")
    return (Path(base) if base else Path.home() / ".config") / "episode-duration-reporter" / "settings.json"


def load_settings(path: Path) -> Settings:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Settings()
    if not isinstance(data, dict):
        raise ValueError("设置文件应为 JSON 对象。")
    return Settings(**{
        field.name: data[field.name]
        for field in fields(Settings)
        if isinstance(data.get(field.name), str)
    })


def save_settings(path: Path, values: Settings) -> None:
    from dataclasses import asdict

    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
    try:
        temp.write_text(json.dumps(asdict(values), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


class ProbeError(ValueError):
    pass


def find_ffprobe() -> str | None:
    local_name = "ffprobe.exe" if os.name == "nt" else "ffprobe"
    bundled = Path(__file__).resolve().with_name(local_name)
    if bundled.is_file():
        return str(bundled)
    return shutil.which("ffprobe")


def make_duration_reader() -> Callable[[Path], Decimal]:
    executable = find_ffprobe()
    try:
        import av
    except (ImportError, OSError) as exc:
        if executable:
            return partial(probe_duration, executable)
        raise ValueError(
            "视频读取依赖未就绪。Windows 请双击 start-windows.bat 安装依赖，"
            "也可按 README 手动安装 Python 依赖。"
        ) from exc

    if av.logging.get_level() is None:
        av.logging.set_level(av.logging.ERROR)
    # Keep identical parser errors visible for each episode's own capture.
    av.logging.set_skip_repeated(False)
    pyav_reader = partial(probe_av_duration, av)
    if not executable:
        return pyav_reader

    def read_duration(video: Path) -> Decimal:
        try:
            return probe_duration(executable, video)
        except ProbeError as ffprobe_error:
            try:
                return pyav_reader(video)
            except ProbeError as pyav_error:
                raise ProbeError(f"ffprobe：{ffprobe_error}；PyAV：{pyav_error}") from pyav_error

    return read_duration


def probe_av_duration(av, video: Path) -> Decimal:
    try:
        # Let Python open the local file, including paths containing Chinese characters on Windows.
        with av.logging.Capture() as logs, video.open("rb") as source, av.open(source, timeout=30) as container:
            stream = next((
                stream for stream in container.streams.video
                if not stream.disposition & av.stream.Disposition.attached_pic
            ), None)
            if stream is None:
                raise ProbeError("文件中找不到视频流。")
            if stream.duration and stream.duration > 0 and stream.time_base:
                return Decimal(stream.duration) * stream.time_base.numerator / stream.time_base.denominator
            if container.duration and container.duration > 0:
                return Decimal(container.duration) / av.time_base
            duration = duration_from_packets(container.demux(stream))
            if duration is not None:
                return duration
    except av.error.InvalidDataError as exc:
        detail = " ".join(" ".join(message.split()) for _, _, message in logs if message.strip())
        if "moov atom not found" in detail.lower():
            detail = "按 MP4/MOV 解析时未找到 moov 元数据（moov atom not found）。"
        raise ProbeError(f"FFmpeg 无法解析视频数据（errno {exc.errno}）。{detail[:400]}") from exc
    except (av.FFmpegError, OSError) as exc:
        details = " ".join(str(exc).split())[:400]
        raise ProbeError(details or "PyAV 无法打开视频或读取视频包。") from exc
    raise ProbeError("已找到视频流，但文件缺少可用于确定时长的元数据或时间信息。")


def duration_from_packets(packets) -> Decimal | None:
    first = newest = previous = end = None
    packet_count = timed_count = measured_count = 0
    measured_duration = Fraction(0)
    for packet in packets:
        if not packet.size:  # PyAV emits an empty flush packet at the end.
            continue
        packet_count += 1
        if not packet.time_base:
            continue
        duration = max(0, packet.duration or 0) * packet.time_base
        if duration > 0:
            measured_duration += duration
            measured_count += 1
        timestamp = packet.pts if packet.pts is not None else packet.dts
        if timestamp is None:
            continue
        timed_count += 1
        start = timestamp * packet.time_base
        first = start if first is None else min(first, start)
        if newest is None or start > newest:
            previous, newest = newest, start
        elif start < newest and (previous is None or start > previous):
            previous = start
        if duration > 0:
            packet_end = start + duration
            end = packet_end if end is None else max(end, packet_end)

    if first is not None and newest is not None and timed_count == packet_count:
        if end is None or end <= newest:
            # A stream with timestamps can still omit the last packet's duration.
            end = newest + (newest - previous) if previous is not None else None
        if end is not None and end > first:
            duration = end - first
            return Decimal(duration.numerator) / duration.denominator
    if packet_count and measured_count == packet_count:
        return Decimal(measured_duration.numerator) / measured_duration.denominator
    return None


def probe_duration(executable: str, video: Path) -> Decimal:
    try:
        result = subprocess.run(
            [
                executable, "-v", "error", "-select_streams", "V:0",
                "-show_entries", "stream=index,duration:format=duration",
                "-of", "json", str(video),
            ],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=30, check=False,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except subprocess.TimeoutExpired as exc:
        raise ProbeError("读取视频时长超时。") from exc
    except OSError as exc:
        raise ProbeError(f"无法运行 ffprobe：{exc}") from exc
    if result.returncode != 0:
        details = " ".join(result.stderr.split())[:400]
        raise ProbeError(details or "ffprobe 无法读取视频。")
    try:
        payload = json.loads(result.stdout)
    except ValueError as exc:
        raise ProbeError("ffprobe 未返回有效的时长信息。") from exc
    streams = payload.get("streams", [])
    if not streams:
        raise ProbeError("文件中找不到视频流。")
    for value in (streams[0].get("duration"), payload.get("format", {}).get("duration")):
        try:
            seconds = Decimal(str(value))
        except InvalidOperation:
            continue
        if seconds.is_finite() and seconds > ZERO:
            return seconds
    raise ProbeError("已找到视频流，但缺少可用的时长元数据。")


@dataclass(frozen=True)
class Episode:
    task: str
    day: str
    operator: str
    name: str
    path: str
    video: str
    seconds: Decimal | None = None
    error: str = ""
    required_video: str = ""


@dataclass(frozen=True)
class Issue:
    task: str
    day: str
    operator: str
    episode: str
    path: str
    reason: str


@dataclass
class ScanResult:
    settings: Settings
    tasks: list[str]
    episodes: list[Episode]
    issues: list[Issue]
    scope: str = "数据根目录"

    @property
    def included(self) -> list[Episode]:
        return [episode for episode in self.episodes if episode.seconds is not None]


Progress = Callable[[int, int], None]


def capture_date(name: str) -> str | None:
    name = name.strip()
    if re.fullmatch(r"[0-9]{8}", name):
        name = f"{name[:4]}-{name[4:6]}-{name[6:]}"
    match = re.fullmatch(r"([0-9]{4})[-_.]([0-9]{1,2})[-_.]([0-9]{1,2})", name)
    if match is None:
        return None
    try:
        return date(*map(int, match.groups())).isoformat()
    except ValueError:
        return None


def scan(
    settings: Settings,
    read_duration: Callable[[Path], Decimal],
    progress: Progress | None = None,
) -> ScanResult:
    root = settings.validate()
    base = root
    result = ScanResult(settings, [], [], [])
    candidates: list[tuple[str, str, str, Path]] = []

    def folders(parent: Path, task: str = "", day: str = "", operator: str = "") -> list[Path]:
        try:
            return sorted(
                (
                    path for path in parent.iterdir()
                    if not path.name.startswith(".") and not path.is_symlink() and path.is_dir()
                    and not getattr(path, "is_junction", lambda: False)()
                ),
                key=lambda path: (path.name.casefold(), path.name),
            )
        except OSError as exc:
            if parent == root:
                raise ValueError(f"无法读取数据根目录：{exc}") from exc
            result.issues.append(Issue(task, day, operator, "", str(parent.relative_to(base)), f"无法读取目录：{exc}"))
            return []

    # Read an existing date ancestor to identify a selected date, operator, episode, or raw folder.
    lineage = (root, *root.parents[:3])
    selected = []
    for depth, directory in enumerate(lineage):
        if not directory.parent.name or not capture_date(directory.name):
            continue
        if depth == 3 and root.name.casefold() != settings.raw_folder.casefold():
            continue
        selected = [directory.parent, *reversed(lineage[:depth + 1])]
        break

    if selected:
        task_dirs = selected[:1]
    else:
        task_dirs = folders(root)
        if any(capture_date(child.name) for child in task_dirs):
            task_dirs = selected = [root]
    if selected:
        base = selected[0].parent
        result.scope = ("任务目录", "日期目录", "采集员目录", "Episode 目录", "视频子目录")[len(selected) - 1]

    for task in task_dirs:
        result.tasks.append(task.name)
        for day in selected[1:2] or folders(task, task.name):
            day_name = capture_date(day.name)
            if not day_name:
                result.issues.append(Issue(
                    task.name, day.name, "", "", str(day.relative_to(base)),
                    "日期目录名无法识别。支持 YYYY-MM-DD、YYYYMMDD、YYYY.MM.DD 和 YYYY_MM_DD。",
                ))
                continue
            for operator in selected[2:3] or folders(day, task.name, day_name):
                for episode in selected[3:4] or folders(operator, task.name, day_name, operator.name):
                    candidates.append((task.name, day_name, operator.name, episode))

    if not candidates and not result.issues:
        names = [part.name for part in selected]
        task, day, operator = (names + ["", "", ""])[:3]
        result.issues.append(Issue(
            task, capture_date(day) or day, operator, "", str(root.relative_to(base)),
            "未找到 Episode 文件夹。请核对任务、日期、采集员、Episode 这几级目录。",
        ))

    total = len(candidates)
    if progress:
        progress(0, total)
    for index, (task, day, operator, episode) in enumerate(candidates, 1):
        raw = episode / settings.raw_folder
        timing = raw / settings.timing_video
        required = raw / settings.required_video
        relative = str(episode.relative_to(base))
        seconds = None
        problems = []
        try:
            if not raw.is_dir():
                problems.append(f"缺少视频目录 {settings.raw_folder}")
            else:
                missing_video = False
                for video in (timing, required):
                    if not video.is_file():
                        problems.append(f"缺少视频 {video.name}")
                        missing_video = True
                    elif video.stat().st_size == 0:
                        problems.append(f"视频文件为空 {video.name}")
                if missing_video:
                    names = sorted(path.name for path in raw.iterdir() if path.is_file())
                    existing = "、".join(names[:8]) if names else "无"
                    if len(names) > 8:
                        existing += f"等 {len(names)} 个文件"
                    problems.append(f"{settings.raw_folder} 里的文件：{existing}")
                if not problems:
                    try:
                        seconds = read_duration(timing)
                    except ProbeError as exc:
                        problems.append(f"无法读取计时视频时长：{exc}")
        except OSError as exc:
            problems.append(f"无法访问视频：{exc}")
        error = "；".join(problems)
        result.episodes.append(Episode(
            task, day, operator, episode.name, relative, str(timing.relative_to(base)), seconds, error,
            required_video=str(required.relative_to(base)),
        ))
        if error:
            result.issues.append(Issue(task, day, operator, episode.name, relative, error))
        if progress:
            progress(index, total)
    return result


@dataclass(frozen=True)
class Sheet:
    name: str
    headers: tuple[str, ...]
    rows: list[tuple]


SCENE_TYPES = ("Without Tac", "With Tac", "With Tac + Ego")
TIME_HEADERS = ("原始视频时长", "合计时长", *SCENE_TYPES)


def scene_type(task: str) -> tuple[str, int]:
    for suffix, index in (("-tac+ego", 2), ("-tac", 1)):
        if task.lower().endswith(suffix):
            return task[:-len(suffix)], index
    return task, 0


def scene_sheet(tasks: dict[str, list[Decimal]]) -> Sheet:
    durations = defaultdict(lambda: [ZERO] * len(SCENE_TYPES))
    counts = defaultdict(int)
    for task, values in tasks.items():
        scene, index = scene_type(task)
        durations[scene][index] += sum(values, ZERO)
        counts[scene] += len(values)

    rows = []
    for scene, parts in sorted(durations.items()):
        total = sum(parts, ZERO)
        rows.append((scene, counts[scene], *(part / 86400 for part in parts),
                     total / 86400, total))
    return Sheet("场景累计", ("场景", "计入条数", *SCENE_TYPES, "合计时长", "原始视频时长（秒）"), rows)


def make_sheets(result: ScanResult) -> list[Sheet]:
    task_day_operator: dict[tuple, list[Decimal]] = defaultdict(list)
    day_operator: dict[tuple, list[Decimal]] = defaultdict(list)
    tasks: dict[str, list[Decimal]] = {task: [] for task in result.tasks}
    for episode in result.included:
        task_day_operator[episode.day, episode.task, episode.operator].append(episode.seconds)
        day_operator[episode.day, episode.operator].append(episode.seconds)
        tasks[episode.task].append(episode.seconds)

    def summarize(name: str, keys: tuple[str, ...], groups: dict[tuple, list[Decimal]]) -> Sheet:
        rows = []
        for group, values in sorted(groups.items()):
            total = sum(values, ZERO)
            rows.append((*group, len(values), total, total / Decimal(86400)))
        return Sheet(name, (*keys, "计入条数", "原始视频时长（秒）", "原始视频时长"), rows)

    details = [
        (
            row.day, row.task, row.operator, row.name, row.path, row.video,
            row.seconds, row.seconds / Decimal(86400) if row.seconds is not None else None,
            "已计入" if row.seconds is not None else "异常", row.error, row.required_video,
        )
        for row in result.episodes
    ]
    issues = [(i.day, i.task, i.operator, i.episode, i.path, i.reason) for i in result.issues]
    return [
        summarize("每天按任务统计", ("日期", "任务", "采集员"), task_day_operator),
        summarize("采集员每日总计", ("日期", "采集员"), day_operator),
        scene_sheet(tasks),
        Sheet("Episode 明细",
              ("日期", "任务", "采集员", "Episode", "Episode 相对路径", "计时视频相对路径",
               "原始视频时长（秒）", "原始视频时长", "状态", "异常说明", "核对视频相对路径"), details),
        Sheet("异常清单", ("日期", "任务", "采集员", "Episode", "相对路径", "原因"), issues),
    ]


def format_duration(seconds: Decimal) -> str:
    whole, fraction = divmod(int((seconds * 1000).to_integral_value()), 1000)
    hours, remainder = divmod(whole, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02}:{minutes:02}:{secs:02}.{fraction:03}"
