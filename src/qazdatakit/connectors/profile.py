"""UN Data country profile, including the year overrides in superscripts."""

from html.parser import HTMLParser

from ..catalog import UN_SERIES, DataError, Dataset
from ..normalization import number
from .public import Rows


class Profile(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[list[str]]] = []
        self.cell = False
        self.sup = False
        self.country = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self.rows.append([])
            self.cell = False
        if tag == "td" and self.rows:
            self.rows[-1].append(["", ""])
            self.cell = True
            self.country_cell = ("class", "countrytable") in attrs
        if tag == "sup":
            self.sup = True

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "tr"):
            self.cell = False
        if tag == "sup":
            self.sup = False

    def handle_data(self, data: str) -> None:
        if self.cell:
            self.rows[-1][-1][int(self.sup)] += data
            if self.country_cell and data.strip() == "Kazakhstan":
                self.country = True


def benchmarks(data: bytes, d: Dataset) -> Rows:
    p = Profile()
    p.feed(data.decode("utf-8"))
    p.close()
    rows: Rows = []
    foot = UN_SERIES[d.id][-1]
    year = d.observed_history.split(", ")[-1] if d.observed_history else ""
    labels = [[" ".join(c[0].split()) for c in row] for row in p.rows]
    if not p.country or labels.count([foot, "", year]) != 1:
        raise DataError("UN country or year note changed")
    header: list[str] = []
    for cells, fields in zip(p.rows, labels, strict=True):
        if len(fields) == 4 and fields[0] == "":
            header = fields
        if not fields or fields[0] != d.indicator:
            continue
        if (
            header != ["", "2015", "2020", "2025"]
            or [v[1] for v in cells] != ["", "", "", foot]
            or rows
        ):
            raise DataError("UN header or footnotes changed")
        for (raw, note), period in zip(cells[1:], header[1:], strict=True):
            value = None if raw.strip() == "..." else number(raw)
            rows.append(
                {
                    "date": year if note else period,
                    "raw_date": period,
                    "region": "Kazakhstan",
                    "raw_region": "Kazakhstan",
                    "raw_value": raw,
                    "value": None if value is None else float(value),
                    "footnote": note,
                }
            )
    if not rows:
        raise DataError("Missing UN benchmark")
    return rows
