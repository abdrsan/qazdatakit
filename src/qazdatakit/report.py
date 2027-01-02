"""Local Excel view of an annual panel. No external workbook connections."""

from typing import Any

import pandas as pd
from openpyxl.chart import LineChart, Reference  # type: ignore[import-not-found]

from .analytics import ECONOMY
from .validation import validate


def write_economy(frame: pd.DataFrame, writer: Any) -> None:
    from openpyxl.styles import Alignment, Font, PatternFill  # type: ignore[import-not-found]
    from openpyxl.utils import get_column_letter  # type: ignore[import-not-found]

    labels = {
        "population": "Population",
        "economy.gdp": "GDP",
        "economy.gdp_per_capita": "GDP per capita",
        "economy.gdp_growth": "GDP growth",
        "inflation": "Consumer price inflation",
    }
    overview = []
    sources = []
    quality = []
    checks = validate(frame)
    for key in ECONOMY:
        meta = frame.attrs["series"][key]
        valid = frame.loc[frame[key].notna()]
        last = valid.iloc[-1] if len(valid) else None
        overview.append(
            [
                labels[key],
                meta["unit"],
                last.date if last is not None else None,
                last[key] if last is not None else None,
            ]
        )
        sources.append(
            [
                key,
                meta["source"],
                meta["url"],
                meta.get("source_updated"),
                meta.get("retrieved_at"),
                (frame.attrs.get("versions") or {}).get(key),
            ]
        )
        quality.append(
            [
                key,
                len(valid),
                len(frame) - len(valid),
                ", ".join(frame.loc[frame[key].isna(), "date"]),
                meta.get("note"),
            ]
        )
    tables = {
        "Overview": pd.DataFrame(
            overview, columns=["Indicator", "Unit", "Latest period", "Latest value"]
        ),
        "Annual data": frame[["date", *ECONOMY]],
        "Sources": pd.DataFrame(
            sources,
            columns=[
                "Indicator",
                "Provider",
                "Source URL",
                "Publisher update",
                "Retrieved",
                "Archive version",
            ],
        ),
        "Quality": pd.DataFrame(
            quality,
            columns=[
                "Indicator",
                "Numeric years",
                "Missing years",
                "Missing periods",
                "Limitations",
            ],
        ),
        "Checks": pd.DataFrame(
            [
                ["Scope", frame.attrs["warning"]],
                ["Mixed revisions", frame.attrs["mixed_revisions"]],
                *checks.issues.items(),
                *[
                    ["Quality flag", str(flag)]
                    for flag in frame.attrs.get("quality_flags", [])
                ],
            ],
            columns=["Check", "Details"],
        ),
    }
    for title, table in tables.items():
        if any(
            isinstance(x, str) and len(x) > 32767
            for row in table.itertuples(index=False, name=None)
            for x in row
        ):
            raise ValueError("Report text exceeds Excel limits")
        table.to_excel(writer, sheet_name=title, index=False)
        sheet = writer.sheets[title]
        sheet.freeze_panes = "B2"
        sheet.auto_filter.ref = sheet.dimensions
        sheet.sheet_view.showGridLines = False
        for column, cells in enumerate(sheet.columns, 1):
            sheet.column_dimensions[get_column_letter(column)].width = min(
                85, max(18, max(len(str(c.value)) for c in cells) + 3)
            )
            for c in cells:
                if c.data_type in ("f", "e"):
                    c.data_type = "s"
                if len(str(c.value)) > 80:
                    c.alignment = Alignment(wrap_text=True, vertical="center")
                    sheet.row_dimensions[c.row].height = 55
                if c.row == 1:
                    c.font = Font(color="FFFFFF", bold=True)
                    c.fill = PatternFill("solid", fgColor="164564")
                elif c.row % 2 == 0:
                    c.fill = PatternFill("solid", fgColor="E5F5F1")
                if (
                    c.data_type == "n"
                    and c.value is not None
                    and title in ("Overview", "Annual data")
                ):
                    c.number_format = "#,##0.00"
    data = writer.sheets["Annual data"]
    for key, position in (("economy.gdp_growth", "A9"), ("inflation", "A25")):
        chart = LineChart()
        chart.title = labels[key] + " (annual %)"
        chart.legend = None
        chart.width = 19
        chart.height = 7.5
        chart.style = 13
        chart.display_blanks = "gap"
        col = ECONOMY.index(key) + 2
        chart.add_data(Reference(data, min_col=col, min_row=2, max_row=len(frame) + 1))
        chart.set_categories(
            Reference(data, min_col=1, min_row=2, max_row=len(frame) + 1)
        )
        writer.sheets["Overview"].add_chart(chart, position)
