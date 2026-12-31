from decimal import Decimal
from unittest import TestCase

from reporter import Episode, ScanResult, Settings
from web_app import preview


class SceneTests(TestCase):
    def test_group_only_scene_sheet(self):
        tasks = ["scene17", "scene17-TAC", "scene17-tac+ego", "scene17-tac-extra"]
        episodes = [
            Episode(task, "2026-01-01", "abc", "episode", "", "", Decimal(i * 3600))
            for i, task in enumerate(tasks, 1)
        ]
        episodes.append(Episode(tasks[1], "", "", "", "", "", None, "异常"))
        report = preview(ScanResult(Settings(), tasks, episodes, []))
        daily, _, scenes, *_ = report["sheets"]
        self.assertEqual(daily["count"], 4)
        self.assertEqual(scenes["count"], 2)
        self.assertEqual(scenes["rows"][0], [
            "scene17", 3, "01:00:00.000", "02:00:00.000", "03:00:00.000",
            "06:00:00.000", "21600.000",
        ])
        self.assertEqual([p["seconds"] for p in report["sceneParts"]], [18000, 7200, 10800])

    def test_board_includes_rows_beyond_preview(self):
        tasks = [f"scene{i:03}" for i in range(501)]
        episode = Episode(tasks[-1], "", "", "", "", "", Decimal(1))
        report = preview(ScanResult(Settings(), tasks, [episode], []))
        self.assertEqual(report["sceneParts"][0]["seconds"], 1)
        self.assertEqual(len(report["sheets"][2]["rows"]), 500)
