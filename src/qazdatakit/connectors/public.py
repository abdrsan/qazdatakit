import json
import math
import re
from datetime import date
from hashlib import sha256
from pathlib import Path
from typing import Any

from defusedxml import ElementTree

from ..catalog import BNS, NB, DataError, Dataset
from ..normalization import iso, number, region
from ..transport import Transport

Rows = list[dict[str, Any]]


def population_value(raw: object) -> int | None:
    n = number(raw)
    if n is None:
        return None
    if n != int(n) or not -(2**63) <= n < 2**63:
        raise DataError("Invalid population integer")
    return int(n)


def wdi(
    net: Transport, d: Dataset, *, snapshot: bool = False, start: int | None = None
) -> tuple[Rows, str, dict[str, Any]]:
    rows: Rows = []
    seen: set[str] = set()
    evidence: dict[str, Any] = {"mode": "snapshot" if snapshot else "remote"}
    for page in range(1, 21):
        first_url = d.url + "?format=json"
        if (
            not snapshot
            or d.id in ("population", "inflation")
            or d.snapshot_page_size == 100
        ):
            url = f"{d.url}?format=json&per_page=100&page={page}"
        else:
            url = first_url if page == 1 else f"{first_url}&page={page}"
        if snapshot:
            name = {"population": "wb", "inflation": "cpi"}.get(
                d.id, f"wdi/{d.indicator}.json"
            )
            try:
                data = (Path(".research") / name).read_bytes()
            except OSError as exc:
                raise DataError(f"Snapshot unavailable for {d.id}") from exc
            evidence.update(snapshot_sha256=sha256(data).hexdigest(), snapshot_url=url)
        else:
            data = net.read(url)
        meta, items = json.loads(data)
        signature = (
            meta["pages"],
            meta["total"],
            date.fromisoformat(meta["lastupdated"]).isoformat(),
        )
        if page == 1:
            expected = signature
        if (
            signature != expected
            or meta["page"] != page
            or str(meta["sourceid"]) != "2"
            or not 1 <= meta["pages"] <= 20
            or not items
        ):
            raise DataError("WDI pagination or source changed")
        for item in items:
            label = item["date"]
            if (
                item["countryiso3code"] != "KAZ"
                or item["indicator"]["id"] != d.indicator
                or not re.fullmatch("[0-9]{4}", label)
                or label in seen
            ):
                raise DataError("Unexpected or duplicate WDI observation")
            seen.add(label)
            raw = item["value"]
            if raw is not None and type(raw) not in (int, float):
                raise DataError("Expected WDI numeric value or null")
            value = (
                population_value(raw)
                if d.id == "population"
                else (float(raw) if raw is not None else None)
            )
            if value is not None and not float("-inf") < value < float("inf"):
                raise DataError("Non-finite WDI value")
            rows.append(
                {
                    "date": label,
                    "region": "Kazakhstan",
                    "value": value,
                    "raw_value": raw,
                    "raw_region": item["country"]["value"],
                    "raw_date": label,
                }
            )
        complete = page == meta["pages"]
        if (complete and len(rows) != meta["total"]) or (
            not complete and len(rows) >= meta["total"]
        ):
            raise DataError("Incomplete WDI response")
        first, last = int(min(seen)), int(max(seen))
        # A bounded recent range is covered by a descending contiguous first page.
        covered = (
            start is not None
            and first <= start <= last
            and last - first + 1 == len(seen)
            and rows[0]["date"] == str(last)
            and len(items) == int(meta["per_page"])
        )
        if complete or snapshot or covered:
            if not complete and (
                len(items) != int(meta["per_page"]) or last - first + 1 != len(seen)
            ):
                raise DataError("Incomplete WDI first page")
            evidence.update(
                pages_read=page,
                pages_total=meta["pages"],
                full_history=complete,
                observed_range=[first, last],
                country_iso3="KAZ",
            )
            return rows, signature[2], evidence
    raise DataError("WDI page limit exceeded")


def bns(net: Transport, area: str) -> Rows:
    rows: Rows = []
    for item in json.loads(net.read(BNS)):
        names = item["termNames"]
        if len(names) != 4 or len(item["terms"]) != 4:
            raise DataError("BNS dimensions changed")
        if names[1:] != ["Всего", "Всего", "Все группы"] or region(names[0]) != area:
            continue
        for p in item["periods"]:
            year = iso(p["date"])[:4]
            if p["name"] != year + " год":
                raise DataError("Unexpected BNS period")
            rows.append(
                {
                    "date": year,
                    "region": area,
                    "value": population_value(p["value"]),
                    "raw_value": p["value"],
                    "raw_region": names[0],
                    "raw_date": p["date"],
                    "term_id": item["terms"][0],
                }
            )
    if not rows:
        raise DataError("No matching BNS total. Check dimensions and geography.")
    return rows


def rates(net: Transport, on: date | None) -> Rows:
    url = NB + (
        "get_rates.cfm?fdate=" + on.strftime("%d.%m.%Y") if on else "rates_all.xml"
    )
    root = ElementTree.fromstring(net.read(url))
    if root.tag != ("rates" if on else "rss"):
        raise DataError("Unexpected FX format")
    rows: Rows = []
    seen: set[str] = set()
    for item in root.findall("item" if on else "channel/item"):
        raw_date = root.findtext("date") if on else item.findtext("pubDate")
        raw = item.findtext("description")
        currency = item.findtext("title")
        quant = int(item.findtext("quant") or "0")
        amount = number(raw)
        if (
            not raw_date
            or not currency
            or not re.fullmatch("[A-Z]{3}", currency)
            or quant <= 0
            or amount is None
        ):
            raise DataError("Invalid FX fields")
        value = float(amount / quant)
        if not math.isfinite(value) or value <= 0:
            raise DataError("Invalid FX rate")
        if currency in seen:
            raise DataError("Duplicate FX currency")
        seen.add(currency)
        day = iso(raw_date)
        if on and day != on.isoformat():
            raise DataError("Unexpected FX date")
        rows.append(
            {
                "date": day,
                "currency": currency,
                "value": value,
                "nominal": quant,
                "raw_value": raw,
                "raw_date": raw_date,
            }
        )
    if len({r["date"] for r in rows}) != 1:
        raise DataError("Missing or mixed FX dates")
    return rows
