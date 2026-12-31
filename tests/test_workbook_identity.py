from io import BytesIO
from zipfile import ZipFile

import httpx
import openpyxl
import pytest

from qazdatakit import Atlas, DataError, Kazakhstan


@pytest.mark.parametrize("mutation", ["title", "id", "member"])
def test_ambiguous_sheet_identity(tmp_path, mutation):
    book = openpyxl.Workbook()
    book.active.title = "First"
    book.create_sheet("Other")
    buf = BytesIO()
    book.save(buf)
    output = BytesIO()
    with ZipFile(buf) as original, ZipFile(output, "w") as changed:
        for name in original.namelist():
            content = original.read(name)
            if name == "xl/workbook.xml":
                if mutation == "title":
                    content = content.replace(b'name="Other"', b'name="FIRST"')
                elif mutation == "id":
                    content = content.replace(b'sheetId="2"', b'sheetId="1"')
                else:
                    changed.writestr(name, content)
                    with pytest.warns(UserWarning, match="Duplicate"):
                        changed.writestr(name, content)
                    continue
            changed.writestr(name, content)
    payload = output.getvalue()
    with Kazakhstan(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, content=payload))
    ) as kz:
        for key in (
            "salary",
            "population_recast",
            "housing.rent",
            "finance.deposits",
            "labor.employed",
        ):
            with pytest.raises(DataError, match="(?i)duplicate"):
                kz.get(key)
    (tmp_path / "kato.xlsx").write_bytes(payload)
    with pytest.raises(DataError, match="(?i)duplicate"):
        Atlas(tmp_path).search()
