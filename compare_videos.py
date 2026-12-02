"""Read-only comparison of two video files."""

import hashlib
import json
import struct
import sys
from pathlib import Path


def top_level_boxes(path, size):
    boxes = []
    with path.open("rb") as stream:
        while len(boxes) < 128 and stream.tell() + 8 <= size:
            offset = stream.tell()
            header = stream.read(8)
            if len(header) < 8:
                break
            length, kind = struct.unpack(">I4s", header)
            if not boxes and kind not in {b"ftyp", b"styp", b"free", b"wide", b"moov", b"moof", b"mdat"}:
                return None
            header_size = 8
            if length == 1:
                extended = stream.read(8)
                if len(extended) != 8:
                    boxes.append({"type": kind.decode("ascii", "replace"), "error": "扩展头被截断"})
                    break
                length = struct.unpack(">Q", extended)[0]
                header_size = 16
            elif length == 0:
                length = size - offset
            box = {"type": kind.decode("ascii", "replace"), "offset": offset, "size": length}
            boxes.append(box)
            if length < header_size or offset + length > size:
                box["error"] = "长度超出文件边界或小于容器块头"
                break
            stream.seek(offset + length)
    return boxes


def inspect(path):
    size = path.stat().st_size
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    report = {
        "文件名": path.name,
        "字节数": size,
        "SHA256": digest.hexdigest(),
        "MP4/MOV 顶层容器块（最多 128 个）": top_level_boxes(path, size),
    }
    try:
        import av
    except (ImportError, OSError):
        report["说明"] = "此 Python 无法加载 PyAV，报告已记录文件大小、哈希和容器块。"
        return report

    av.logging.set_level(av.logging.ERROR)
    av.logging.set_skip_repeated(False)
    try:
        with av.logging.Capture() as logs, path.open("rb") as stream, av.open(stream, timeout=30) as container:
            report["读取器"] = f"PyAV {av.__version__}"
            report["容器格式"] = container.format.name
            report["容器时长（秒）"] = container.duration / av.time_base if container.duration is not None else None
            report["视频流"] = [
                {
                    "编码": video.codec_context.name,
                    "宽": video.width,
                    "高": video.height,
                    "视频流时长（秒）": float(video.duration * video.time_base)
                    if video.duration is not None and video.time_base is not None else None,
                }
                for video in container.streams.video
                if not video.disposition & av.stream.Disposition.attached_pic
            ]
    except (av.FFmpegError, OSError) as exc:
        report["读取器"] = f"PyAV {av.__version__}"
        report["错误码"] = exc.errno
        report["错误信息"] = str(exc).split(": '")[0]
        report["解析日志"] = [message.strip() for _, _, message in logs if message.strip()]
    return report


def compare(first, second):
    return [
        {"顺序": "第一个（基准文件）", **inspect(first)},
        {"顺序": "第二个（对比文件）", **inspect(second)},
    ]


def main():
    if len(sys.argv) == 3:
        print(json.dumps(compare(*(Path(name) for name in sys.argv[1:])), ensure_ascii=False, indent=2))
        return

    import tkinter as tk
    from tkinter import filedialog, messagebox

    window = tk.Tk()
    window.withdraw()
    window.attributes("-topmost", True)
    try:
        first = filedialog.askopenfilename(parent=window, title="选择第一个视频（原件或能打开的文件）")
        if not first:
            return
        second = filedialog.askopenfilename(parent=window, title="选择第二个视频（副本或打不开的文件）")
        if not second:
            return
        result = compare(Path(first), Path(second))
        destination = filedialog.asksaveasfilename(
            parent=window, title="保存视频对比报告", initialfile="video-comparison.txt",
            defaultextension=".txt", filetypes=[("文本文件", "*.txt")],
        )
        if destination:
            output = Path(destination)
            if output.exists() and any(output.samefile(video) for video in (first, second)):
                messagebox.showerror("请选择新的保存位置", "报告和原视频需要使用不同的文件路径。", parent=window)
                return
            output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            messagebox.showinfo("对比完成", f"报告已保存到\n{output}", parent=window)
    except OSError as error:
        messagebox.showerror("对比未完成", str(error), parent=window)
    finally:
        window.destroy()


if __name__ == "__main__":
    main()
