from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from reporter import Settings, make_sheets, scan


class ScanTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "data"
        self.task = self.root / "scene3_paper_cup_tidying"
        self.day = self.task / "2026-11-30"
        self.operator = self.day / "abc"
        self.episode = self.operator / "episode_20261130_130715_test"
        self.raw = self.episode / "raw"
        self.raw.mkdir(parents=True)
        self.left = self.raw / "left_arm_fisheye.mp4"
        self.right = self.raw / "right_arm_fisheye.mp4"
        self.left.write_bytes(b"left video")
        self.right.write_bytes(b"right video")

    def scan_folder(self, folder):
        def read_duration(path):
            self.assertEqual(path, self.left)
            return Decimal("15")

        return scan(Settings(root=str(folder)), read_duration)

    def test_can_scan_from_any_level_of_the_recording_tree(self):
        for folder in (self.root, self.task, self.day, self.operator, self.episode, self.raw):
            with self.subTest(folder=folder.name):
                result = self.scan_folder(folder)
                self.assertEqual(result.issues, [])
                self.assertEqual(len(result.included), 1)
                row = result.included[0]
                self.assertEqual((row.task, row.day, row.operator, row.name), (
                    self.task.name, "2026-11-30", self.operator.name, self.episode.name,
                ))
                self.assertEqual(row.video, str(self.left.relative_to(self.root)))
                self.assertEqual(row.required_video, str(self.right.relative_to(self.root)))

    def test_selected_operator_limits_scope_and_date_is_normalized(self):
        day = self.day.rename(self.task / "20261130")
        operator = day / self.operator.name
        self.left = operator / self.episode.name / "raw" / self.left.name
        other_episode = day / "def" / "episode_other"
        other_episode.mkdir(parents=True)
        result = self.scan_folder(operator)
        self.assertEqual(result.issues, [])
        self.assertEqual([(row.day, row.operator) for row in result.episodes], [("2026-11-30", "abc")])

    def test_missing_video_keeps_episode_details_and_names_present_files(self):
        renamed = self.right.rename(self.raw / "right_different_name.mp4")
        result = self.scan_folder(self.episode)
        self.assertEqual(result.included, [])
        self.assertEqual(len(result.episodes), 1)
        self.assertEqual(result.issues[0].operator, self.operator.name)
        self.assertIn(self.right.name, result.issues[0].reason)
        self.assertIn(renamed.name, result.issues[0].reason)
        details = next(sheet for sheet in make_sheets(result) if sheet.name == "Episode 明细")
        self.assertEqual(len(details.headers), len(details.rows[0]))

    def test_empty_directory_has_a_diagnostic(self):
        empty = self.root.parent / "empty"
        empty.mkdir()
        result = self.scan_folder(empty)
        self.assertEqual(result.episodes, [])
        self.assertIn("未找到 Episode", result.issues[0].reason)

    def test_export_weekly_operator_and_daily_totals(self):
        from shutil import copytree

        from openpyxl import load_workbook
        from workbook import export_workbook

        for task, day, operator in [
            ("other", "2026-11-30", "abc"),
            ("other", "2026-11-30", "def"),
            ("other", "2026-12-06", "abc"),
            ("other", "2026-12-07", "abc"),
        ]:
            copytree(self.raw, self.root / task / day / operator / "episode_test" / "raw")
        (self.operator / "episode_invalid").mkdir()
        result = scan(Settings(root=str(self.root)), lambda path: Decimal("15.25"))
        output = self.root / "report.xlsx"
        export_workbook(result, output)
        book = load_workbook(output)
        self.addCleanup(book.close)
        self.assertEqual(book.sheetnames[:2], ["采集员每周总计", "每日审计时长"])
        weekly, daily = book.worksheets[:2]
        self.assertEqual([row[:-1] for row in list(weekly.values)[1:]], [
            ("2026-11-30", "2026-12-06", "abc", 3, 45.75),
            ("2026-11-30", "2026-12-06", "def", 1, 15.25),
            ("2026-12-07", "2026-12-13", "abc", 1, 15.25),
        ])
        self.assertEqual([row[:-1] for row in list(daily.values)[1:]], [
            ("2026-11-30", 3, 45.75),
            ("2026-12-06", 1, 15.25),
            ("2026-12-07", 1, 15.25),
        ])
