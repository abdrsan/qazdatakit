"""Build a private self-contained report from local publisher snapshots."""

import argparse
import json
from pathlib import Path

from qazdatakit import Atlas, Kazakhstan
from qazdatakit.catalog import INTERNATIONAL, REGIONAL, UN_SERIES
from qazdatakit.geography import RECORDS


def build(atlas: Atlas, output: Path, *, refresh: bool = False) -> None:
    reports = {
        f"{a}-{b}": atlas.compare(a, b)
        for a in range(2010, 2025)
        for b in range(a + 1, 2026)
    }
    districts = {
        code: {
            "place": atlas.places[code],
            "series": [
                [r[k] for k in ("year", "total", "male", "female", "urban", "rural")]
                for r in rows.values()
            ],
        }
        for code, rows in atlas.population.items()
    }
    national = {}
    with Kazakhstan(snapshot=True) as kz:
        for d in kz.sources():
            if d.source != "World Bank WDI":
                continue
            df = kz.get(d.id)
            national[d.id] = {
                "title": d.names["ru"],
                "unit": d.unit,
                "url": df.attrs["snapshot_url"],
                "updated": df.attrs["source_updated"],
                "values": dict(zip(df.date, df.raw_value, strict=True)),
            }
    regional = {}
    if refresh:
        with Kazakhstan() as live:
            for key in sorted(REGIONAL | set(UN_SERIES) | INTERNATIONAL):
                df = live.get(key)
                d = live.describe(key)
                info = {
                    "title": d.names["ru"],
                    "unit": d.unit,
                    "url": d.url,
                    "source": d.source,
                    "releases": d.releases,
                    "updated": df.attrs["source_updated"],
                    "retrieved": df.attrs["retrieved_at"],
                    "note": d.note,
                }
                if key in UN_SERIES or key in INTERNATIONAL:
                    national[key] = {
                        **info,
                        "values": json.loads(df.set_index("date").value.to_json()),
                    }
                    continue
                values = {}
                for r in df.itertuples():
                    if r.region == "Kazakhstan":
                        continue
                    name = (
                        RECORDS[r.region][2]
                        if r.region in RECORDS
                        else "Южно-Казахстанская область"
                        if r.region == "South Kazakhstan"
                        else r.raw_region
                    )
                    values.setdefault(r.date, {})[name] = (
                        None if r.observation_status != "reported" else r.value
                    )
                regional[key] = {**info, "values": values}
    payload = json.dumps(
        [
            reports,
            districts,
            [[c, r["rus_name"], r["kaz_name"]] for c, r in atlas.places.items()],
            national,
            regional,
        ],
        allow_nan=False,
        ensure_ascii=False,
        separators=(",", ":"),
    ).replace("<", "\\u003c")
    html = Path(__file__).with_suffix(".html").read_text(encoding="utf-8")
    with output.open("x", encoding="utf-8") as f:
        f.write(html.replace("/*DATA*/", payload))


if __name__ == "__main__":
    Path("local").mkdir(exist_ok=True)
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Add regional and international series via live requests",
    )
    parser.add_argument(
        "--output", type=Path, default=Path("local/QazDataKit-Data.html")
    )
    args = parser.parse_args()
    build(Atlas(), args.output, refresh=args.refresh)
