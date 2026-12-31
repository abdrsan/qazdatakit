"""Print summary evidence only. No raw observations, URLs with tokens or private paths."""

import json

from qazdatakit import Kazakhstan


def audit():
    results = {}
    with Kazakhstan() as kz:
        for d in kz.sources():
            f = kz.get(d.id)
            numeric = f[f.value.notna()]
            assert len(numeric) and f.attrs["mode"] == "remote"
            assert not f.duplicated(
                ["date", "currency" if d.id == "exchange_rates" else "region"]
            ).any()
            results[d.id] = {
                "retrieved_utc": f.attrs["retrieved_at"],
                "source_updated": f.attrs["source_updated"],
                "rows": len(f),
                "numeric": len(numeric),
                "first_numeric": min(numeric.date),
                "last_numeric": max(numeric.date),
                "request_count": len(f.attrs["requests"]),
                "selection": "all covered areas"
                if "geography_level" in f
                else "current quotes"
                if d.id == "exchange_rates"
                else "national",
            }
    return results


if __name__ == "__main__":
    print(json.dumps(audit(), indent=2))
