# episode-duration-reporter

数采时长统计桌面应用。选择数据目录，预览统计结果，再导出一个 Excel 工作簿。应用以只读方式访问原始采集目录。

## 安装与启动

需要 Python 3.10 或更新版本和 Tkinter。Windows 可用 [Python 官方安装包](https://www.python.org/downloads/windows/)。双击 `start-windows.bat` 即可启动，缺少依赖时脚本会先用 pip 安装，首次安装可能需要联网。

程序优先使用系统 PATH 或项目目录里的 `ffprobe`。找不到时由 Python 的 PyAV 读取视频，无需单独安装 FFmpeg。

也可以在项目目录中手动安装依赖并启动：

```powershell
py -3 -m pip install -r requirements.txt
py -3 app.py
```

Linux 可通过 `python3 -m pip install -r requirements.txt` 安装依赖，再运行 `python3 app.py`。系统需有 Tkinter。

## 操作

1. 在「数据根目录」选择包含任务目录的文件夹，例如 `D:\data`。
2. 核对视频子目录和两个文件名，点击「扫描预览」。所有路径和文件名均可编辑，设置保存在当前用户的配置目录。
3. 查看各页预览和异常清单，点击「导出 Excel」并选择报表位置。页面最多预览每张表前 500 行，Excel 包含全量。

## 目录结构和统计口径

```text
data/
└── scene3_paper_cup_tidying/
    └── 2026-01-01/
        └── abc/
            └── episode_20260101_090000_a1b2c3d4/
                └── raw/
                    ├── left_arm_fisheye.mp4
                    └── right_arm_fisheye.mp4
```

任务、日期和采集员取自相应层级的目录名。日期格式为 `YYYY-MM-DD`。每个任务目录对应一个场景累计项。隐藏目录和目录链接会跳过。

默认只累计左腕 `raw` 视频的完整时长，同时检查右腕文件存在且非空。时长优先取第一个视频流的时长，该字段缺失时使用容器时长。缺少任一路视频、视频为空或计时视频不可读的 episode 记为异常，并排除在合计之外。应用没有使用网页裁剪区间，也没有解码复检两路视频的内容。请把需纳入统计的录制按此目录结构归档。

Excel 含五张表：每天按任务统计、采集员每日总计、场景累计、Episode 明细、异常清单。时长按原值累计，显示为秒数与可超过 24 小时的时分秒。
