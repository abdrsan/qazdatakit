"""Stage static metadata. The temporary archive never goes into the site."""

import argparse
import json
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory

from qazdatakit import Kazakhstan
from qazdatakit.living import interval, manifest, recent_check

FIELDS = (
    "last_checked_at",
    "last_successful_fetch_at",
    "source_updated_at",
    "first_observation_period",
    "latest_observation_period",
    "freshness_status",
    "quality_warnings",
    "methodology_version",
)
COHORTS = {1: "daily", 7: "weekly", 30: "monthly", 90: "quarterly"}


IDENTITY = (
    "dataset_id",
    "source",
    "source_url",
    "indicator",
    "unit",
    "geography",
    "expected_update_frequency",
    "license",
    "limitations",
)
REGRESSIONS = {"period_regression", "history_truncated", "publication_regression"}


def regression(row, new):
    latest = row["latest_observation_period"]
    first = row["first_observation_period"]
    published = row["source_updated_at"]
    if latest and (
        not new["latest_observation_period"]
        or new["latest_observation_period"] < latest
    ):
        return "period_regression"
    if (
        row["dataset_id"] != "exchange_rates"
        and first
        and (
            not new["first_observation_period"]
            or new["first_observation_period"] > first
        )
    ):
        return "history_truncated"
    if published and new["source_updated_at"] and new["source_updated_at"] < published:
        return "publication_regression"
    return None


def build(output, checks=None):
    output.mkdir(parents=True, exist_ok=True)
    path = output / "catalog.json"
    previous = json.loads(path.read_text(encoding="utf8")) if path.exists() else {}
    rows = {}
    cards = []
    for d in Kazakhstan.sources():
        m = manifest(d)
        key = d.id
        baseline = d.live_check or {}
        m.update(
            last_checked_at=baseline.get("retrieved_utc"),
            last_successful_fetch_at=baseline.get("retrieved_utc"),
            source_updated_at=baseline.get("source_updated"),
            first_observation_period=baseline.get("first_numeric"),
            latest_observation_period=baseline.get("last_numeric"),
        )
        row = {f: m[f] for f in (*IDENTITY, "check_interval_seconds", *FIELDS)}
        old = previous.get(key, {})
        if all(f in old and old[f] == row[f] for f in IDENTITY) and all(
            f in old for f in FIELDS
        ):
            row.update({f: old[f] for f in FIELDS})
        new = (checks or {}).get(key)
        if new:
            if new["action"] == "failed":
                row.update(
                    last_checked_at=new["last_checked_at"],
                    freshness_status="UNKNOWN"
                    if new.get("freshness_status") == "UNKNOWN"
                    else "SOURCE_UNAVAILABLE",
                    quality_warnings=list(
                        dict.fromkeys(["check_failed", *row["quality_warnings"]])
                    ),
                )
            elif warning := regression(row, new):
                row.update(
                    last_checked_at=new["last_checked_at"],
                    freshness_status="UNKNOWN",
                    quality_warnings=list(
                        dict.fromkeys([warning, *row["quality_warnings"]])
                    ),
                )
            else:
                row.update({f: new[f] for f in FIELDS})
        if row["freshness_status"] == "CURRENT" and not recent_check(
            d, row["last_checked_at"]
        ):
            row["freshness_status"] = "UNKNOWN"
        row.update(
            names=d.names,
            metadata_fragment="#" + key,
            example=f'kz.get("{key}")',
            citation=f"qazdata cite {key} --warehouse study.sqlite",
            method=d.method,
            selection=baseline.get("selection"),
        )
        rows[key] = row
        if new:
            print(
                key,
                d.source,
                row["freshness_status"],
                ",".join(f for f in FIELDS if row[f] != old.get(f)) or "unchanged",
            )
        e = escape
        cards.append(f"""<article id="{e(key)}"><small>{e(d.source)} · {e(row["freshness_status"])}</small>
<h2>{e(d.names["en"])}</h2><b lang="ru">{e(d.names["ru"])}</b> · <span lang="kk">{e(d.names.get("kk", ""))}</span>
<p>{e(d.geography)} · {e(d.unit)} · {e(row["expected_update_frequency"])}</p>
<p>{e(str(row["first_observation_period"] or "?"))} – {e(str(row["latest_observation_period"] or "?"))} · Checked / Проверено {e(str(row["last_checked_at"] or "?"))}</p>
<p>Last download / Последняя загрузка {e(str(row["last_successful_fetch_at"] or "?"))}<br>Publisher update / Обновление источника {e(str(row["source_updated_at"] or "?"))}</p>
<p>{e(d.note)} {e(", ".join(row["quality_warnings"]))}</p>
<code>{e(row["example"])}</code><br><code>{e(row["citation"])}</code>
<p><a href="{e(d.url)}">Source / Источник</a> · <a href="{e(m["license"])}">Terms / Условия</a></p></article>""")
    page = (
        """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>QazDataKit · Каталог</title><style>body{margin:5vw auto;padding:0 5vw;max-width:1120px;background:#f5f7f6;color:#123639;font:16px/1.5 system-ui}h1{font-size:clamp(32px,6vw,72px);margin:0}a,small{color:#076966}input{padding:14px;width:100%;box-sizing:border-box;font:inherit;border:1px solid #087466;border-radius:8px}main{margin-top:24px;display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,330px),1fr));gap:16px}article{overflow-wrap:anywhere;background:white;padding:22px;border-top:4px solid #087466}h2{line-height:1.2}code{font-size:14px}</style>
<h1>QazDataKit</h1><p>Kazakhstan data catalog · Каталог данных Казахстана · <a href="catalog.json">JSON</a></p>
<p>Status at last check. Cite the provider after archiving data with qazdata refresh.<br>Статус на дату проверки. После загрузки через qazdata refresh цитируйте поставщика.</p>
<input type="search" aria-label="Search / Поиск" placeholder="Search / Поиск / Іздеу"><main>"""
        + "".join(cards)
        + """</main><script>document.querySelector('input').oninput=e=>document.querySelectorAll('article').forEach(a=>a.hidden=!a.textContent.toLowerCase().includes(e.target.value.trim().toLowerCase()))</script></html>"""
    )
    for name, body in (
        ("index.html", page),
        ("catalog.json", json.dumps(rows, ensure_ascii=False, indent=2)),
    ):
        tmp = output / (name + ".tmp")
        tmp.write_text(body, encoding="utf8")
        tmp.replace(output / name)
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path("local/hardening/site"))
    parser.add_argument("--check", choices=[*COHORTS.values(), "all"])
    args = parser.parse_args()
    checks = {}
    if args.check:
        ids = [
            d.id
            for d in Kazakhstan.sources()
            if args.check in ("all", COHORTS[interval(d) // 86400])
        ]
        with (
            TemporaryDirectory(dir=".") as folder,
            Kazakhstan(warehouse=Path(folder) / "tmp.sqlite") as client,
        ):
            checks = client.refresh(ids)
    rows = build(args.output, checks)
    raise SystemExit(
        int(
            any(
                checks[k]["action"] == "failed"
                or REGRESSIONS.intersection(rows[k]["quality_warnings"])
                for k in checks
            )
        )
    )
