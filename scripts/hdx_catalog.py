"""Normalize public CKAN metadata. No resource downloads or access tokens."""

import json
from datetime import date

from qazdatakit.transport import Transport

ENDPOINT = (
    "https://data.humdata.org/api/3/action/package_search?fq=groups%3Akaz&rows=100"
)
TOPICS = {
    "health": "health disease coronavirus hospital medical",
    "education": "education school unesco",
    "transport": "airport port road railway shipment",
    "geography": "administrative boundar place geograph settlement division",
    "environment": "rainfall flood climate vegetation emission forest fire protected storm rivers waterway",
    "demography": "population census age gender birth pregnancies",
    "finance": "debt financial funding bank credit",
    "economy": "trade economy price enterprise sector poverty",
    "infrastructure": "infrastructure building development accessibility urban",
    "energy": "energy mining",
    "agriculture": "agriculture rural food",
    "social": "social refugee displacement displaced human",
}


def collect(read):
    packages = {}
    total = None
    for start in range(0, 10000, 100):
        response = json.loads(read(ENDPOINT + (f"&start={start}" if start else "")))
        page = response["result"]
        if (
            not response["success"]
            or total not in (None, page["count"])
            or not page["results"]
        ):
            raise ValueError("CKAN response changed")
        total = page["count"]
        for item in page["results"]:
            name = item["name"]
            if name in packages or "kaz" not in {g["name"] for g in item["groups"]}:
                raise ValueError("Duplicate package or wrong country")
            packages[name] = item
        if len(packages) == total:
            break
    if len(packages) != total:
        raise ValueError("Incomplete CKAN results")
    records = []
    for name, x in sorted(packages.items()):
        if (
            len(x["groups"]) != 1
            or x["private"]
            or x["archived"]
            or x["is_requestdata_type"]
            or not x["resources"]
        ):
            continue
        title = x["title"]
        category = next(
            (
                k
                for k, words in TOPICS.items()
                if any(w in title.lower() for w in words.split())
            ),
            "humanitarian",
        )
        records.append(
            {
                "id": "hdx." + name,
                "title": title,
                "names": {"en": title},
                "category": category,
                "source": x["dataset_source"] or x["organization"]["title"],
                "url": "https://data.humdata.org/dataset/" + name,
                "format": ", ".join(
                    sorted({r["format"] or "unknown" for r in x["resources"]})
                ),
                "terms": x["license_title"],
                "observed_history": x["dataset_date"],
                "geography": "Kazakhstan, subnational"
                if x["subnational"]
                else "Kazakhstan",
                "checked": date.today().isoformat(),
                "refresh_code": str(x["data_update_frequency"]),
            }
        )
    return records


if __name__ == "__main__":
    client = Transport(30, 1, 0, None)
    try:
        records = collect(client.read)
    finally:
        client.http.close()
    print(json.dumps(records, ensure_ascii=False, indent=2))
