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

    def test_latest_valid_day_per_scene_and_type(self):
        tasks = ["scene17", "scene17-tac", "scene18-tac+ego"]
        episodes = [
            Episode(tasks[i], f"2026-03-0{day}", "", "", "", "",
                    Decimal(seconds) if seconds else None)
            for i, day, seconds in [(0, 2, 5), (1, 5, 6), (1, 3, 7), (2, 8, 9), (1, 9, 0)]
        ]
        report = preview(ScanResult(Settings(), tasks, episodes, []))
        self.assertEqual(report["firstDay"], "2026-03-02")
        self.assertEqual(report["trend"][-1]["day"], "2026-03-08")
        scene, other = report["sceneDistribution"]
        self.assertEqual([part["latest"] for part in scene["parts"]], ["2026-03-02", "2026-03-05"])
        self.assertEqual(scene["parts"][1]["seconds"], 13)
        self.assertEqual(other["parts"][0]["latest"], "2026-03-08")
