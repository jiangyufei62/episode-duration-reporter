"""Export the same tables shown in the desktop preview."""

from __future__ import annotations

import tempfile
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from reporter import TIME_HEADERS, ScanResult, make_sheets


def export_workbook(result: ScanResult, destination: Path) -> None:
    if destination.suffix.lower() != ".xlsx":
        raise ValueError("报表文件名须以 .xlsx 结尾。")

    workbook = Workbook()
    workbook.remove(workbook.active)
    workbook.properties.title = "数采时长统计"
    workbook.properties.description = (
        f"扫描目录：{result.settings.root}；"
        f"计时视频：{result.settings.raw_folder}/{result.settings.timing_video}；"
        f"同时核对：{result.settings.required_video}。"
    )
    heading_fill = PatternFill(fill_type="solid", fgColor="17324D")
    alternate_fill = PatternFill(fill_type="solid", fgColor="F1F5F9")
    for sheet in make_sheets(result):
        worksheet = workbook.create_sheet(sheet.name)
        worksheet.append(sheet.headers)
        worksheet.row_dimensions[1].height = 24
        formats = {}
        widths = []
        for column, header in enumerate(sheet.headers, 1):
            cell = worksheet.cell(1, column)
            cell.fill = heading_fill
            cell.font = Font(bold=True, color="FFFFFF")
            cell.alignment = Alignment(vertical="center")
            widths.append(len(header) * 2 + 4)
            if header in TIME_HEADERS:
                formats[column] = "[h]:mm:ss.000"
            elif header == "原始视频时长（秒）":
                formats[column] = "0.000"
        for number, row in enumerate(sheet.rows, 2):
            for column, value in enumerate(row, 1):
                cell = worksheet.cell(number, column, float(value) if isinstance(value, Decimal) else value)
                if isinstance(value, str):
                    # Treat directory names and diagnostic strings as text, even when they start with '='.
                    cell.data_type = "s"
                    width = sum(2 if ord(char) > 255 else 1 for char in value)
                    widths[column - 1] = min(80, max(widths[column - 1], width + 2))
                if column in formats:
                    cell.number_format = formats[column]
                if number % 2 == 0:
                    cell.fill = alternate_fill
        for column, width in enumerate(widths, 1):
            worksheet.column_dimensions[get_column_letter(column)].width = width
        worksheet.freeze_panes = "A2"
        worksheet.auto_filter.ref = worksheet.dimensions

    with tempfile.NamedTemporaryFile(dir=destination.parent, suffix=".xlsx", delete=False) as output:
        temp = Path(output.name)
    try:
        workbook.save(temp)
        temp.replace(destination)
    finally:
        workbook.close()
        temp.unlink(missing_ok=True)
