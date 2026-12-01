# episode-duration-reporter

数采时长统计工具。在本机浏览器选择数据目录，预览统计结果，再导出 Excel。工具仅读取原始采集目录，网页服务只监听本机 `127.0.0.1`，视频和报表均留在本机。

## 安装与启动

需要 Python 3.10 或更新版本。Windows 可用 [Python 官方安装包](https://www.python.org/downloads/windows/)。双击 `start-windows.bat` 会自动打开默认浏览器。缺少依赖时脚本会先用 pip 安装，首次安装可能需要联网。若浏览器没有自动打开，可复制启动窗口里显示的 `http://127.0.0.1:…` 地址。使用期间保持启动窗口开启。

程序优先使用系统 PATH 或项目目录里的 `ffprobe`。找不到时由 Python 的 PyAV 读取视频，无需单独安装 FFmpeg。

也可以在项目目录中手动安装依赖并启动：

```powershell
py -3 -m pip install -r requirements.txt
py -3 web_app.py
```

Linux 可通过 `python3 -m pip install -r requirements.txt` 安装依赖，再运行 `python3 web_app.py`。原桌面界面可用 `python app.py` 启动。

「选择文件夹」按钮通过 Tkinter 打开系统窗口。如果 Python 安装中没有 Tkinter，可直接粘贴路径。

## 操作

1. 在「扫描目录」选择 `D:\data` 统计全部任务。也可以直接选择某个任务、日期、采集员、Episode 或其 `raw` 目录，只统计选中的范围。
2. 按需展开「视频目录和文件名」修改对应值，再点击「扫描预览」。设置保存在当前用户的配置目录。
3. 扫描后查看总时长和最近八个有计入视频的采集日。左侧可切换报表，点击顶部的「异常记录」可直接打开异常清单。
4. 在「Episode 明细」按状态筛选或搜索，每行点击「查看」可在右侧看到两路视频的完整相对路径。页面最多预览每张表前 500 行。
5. 点击「导出 Excel」下载完整报表。保存位置由浏览器的下载设置决定。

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

任务、日期和采集员取自相应层级的目录名。支持 `YYYY-MM-DD`、`YYYYMMDD`、`YYYY.MM.DD` 和 `YYYY_MM_DD`，报表统一显示为 `YYYY-MM-DD`。路径以包含任务文件夹的数据根目录为起点。每个任务目录对应一个场景累计项。隐藏目录和目录链接会跳过。

默认只累计左腕 `raw` 视频的完整时长，同时检查右腕文件存在且非空。时长优先取第一个视频流的时长，该字段缺失时使用容器时长。缺少任一路视频、视频为空或计时视频不可读的 episode 记为异常，并排除在合计之外。应用没有使用网页裁剪区间，也没有解码复检两路视频的内容。请把需纳入统计的录制按此目录结构归档。

Excel 含五张表：每天按任务统计、采集员每日总计、场景累计、Episode 明细、异常清单。时长按原值累计，显示为秒数与可超过 24 小时的时分秒。
