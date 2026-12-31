"""Subset used by the read-only BNS adapter. Replace with types-openpyxl when available."""

from collections.abc import Iterator
from io import BytesIO
from typing import Literal, Protocol

class _Cell(Protocol):
    value: object

class _Sheet(Protocol):
    def __getitem__(self, key: str) -> _Cell: ...
    def iter_rows(
        self, *, max_row: int, max_col: int, values_only: Literal[True]
    ) -> Iterator[tuple[object, ...]]: ...

class _Book(Protocol):
    sheetnames: list[str]
    def __getitem__(self, key: str) -> _Sheet: ...
    def close(self) -> None: ...

def load_workbook(
    filename: BytesIO,
    *,
    read_only: Literal[True],
    data_only: Literal[True],
    keep_links: Literal[False],
) -> _Book: ...
