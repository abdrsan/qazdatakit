"""Report metadata changes for review. Never promote a series on metadata alone."""

import csv
import json
from io import StringIO

from qazdatakit import Kazakhstan
from qazdatakit.catalog import ENERGY_BOOK, INTERNATIONAL
from qazdatakit.connectors.international import energy_metadata

IMF_INDEX = "https://www.imf.org/external/datamapper/api/v2/indicators"


def compare(kz):
    index = json.loads(kz.net.read(IMF_INDEX))["indicators"]
    upstream = {
        "IMF WEO": {
            k: (m["label"].strip().replace("\n", " "), m["unit"])
            for k, m in index.items()
            if m.get("dataset") == "WEO"
        },
        "OWID Energy": {
            r["column"]: (r["title"], r["unit"])
            for r in csv.DictReader(StringIO(energy_metadata(kz.net.read(ENERGY_BOOK))))
            if r["unit"]
        },
    }
    report = {}
    for provider, fields in upstream.items():
        known = {
            d.indicator: (d.names["en"], d.unit)
            for d in kz.sources()
            if d.id in INTERNATIONAL and d.source == provider
        }
        report[provider] = {
            "unreviewed": sorted(fields.keys() - known.keys()),
            "absent": sorted(known.keys() - fields.keys()),
            "changed": sorted(
                k for k in fields.keys() & known.keys() if fields[k] != known[k]
            ),
        }
    return report


if __name__ == "__main__":
    with Kazakhstan() as kz:
        print(json.dumps(compare(kz), indent=2))
