"""Citations distinguish inspecting a catalog from accessing observations."""

import json
import re
from datetime import UTC, datetime
from typing import Any

FORMATS = ("text", "apa", "bibtex", "json", "csl-json")


def render(m: dict[str, Any], fmt: str) -> str:
    from . import __version__

    if fmt not in FORMATS:
        raise ValueError("Choose " + ", ".join(FORMATS))
    captured = m["retrieved_at"]
    accessed = (captured or datetime.now(UTC).isoformat())[:10]
    author = m["source"]
    title = m["title"]
    url = m["source_url"]
    version = m["dataset_version"]
    period = (
        f"{m['first_observation_period']}–{m['latest_observation_period']}"
        if version
        else None
    )
    kind = "Data set" if captured else "Catalog metadata only"
    transformations = "Kazakhstan selection, normalized dates and numeric values"
    if m["dataset_id"] == "exchange_rates":
        transformations += ", quotes per currency unit"
    details = {
        "QazDataKit": __version__,
        "Local version": version,
        "Period": period,
        "Unit": m["unit"],
        "Methodology": m["methodology_version"],
        "Credits": m["credits"],
        "Processing": transformations if captured else None,
        "Terms": m["license"],
        "Checksum format": m["checksum_format"],
        "Checksum": m["checksum"],
        "Limitations": m["limitations"],
        "Warnings": ", ".join(m["quality_warnings"]),
    }
    note = ". ".join(f"{key} {value}" for key, value in details.items() if value)
    uid = m["dataset_id"] + "-" + (m["checksum"] or "catalog")
    if fmt == "json":
        return json.dumps(
            {
                **m,
                "accessed": accessed,
                "kind": kind,
                "qazdatakit_version": __version__,
                "transformations": transformations if captured else None,
                "public_metadata_url": None,
            },
            ensure_ascii=False,
        )
    if fmt == "csl-json":
        return json.dumps(
            {
                "id": uid,
                "type": "dataset" if captured else "webpage",
                "author": [{"literal": author}],
                "title": title,
                "URL": url,
                "accessed": {"date-parts": [list(map(int, accessed.split("-")))]},
                "note": kind + ". " + note,
            },
            ensure_ascii=False,
        )
    if fmt == "bibtex":
        fields = {
            "author": "{" + author + "}",
            "title": title,
            "url": url,
            "urldate": accessed,
            "note": kind + ". " + note,
        }

        def escape(value: str) -> str:
            return re.sub(
                r"([&%$#_{}])", r"\\\1", value.replace(chr(92), r"\textbackslash ")
            ).replace("\n", " ")

        fields = {key: escape(val) for key, val in fields.items()}
        fields["author"] = "{" + escape(author) + "}"
        return (
            "@misc{qdk"
            + re.sub("[^a-zA-Z0-9]", "", uid)
            + ",\n"
            + ",\n".join("  " + key + " = {" + val + "}" for key, val in fields.items())
            + "\n}"
        )
    if fmt == "apa":
        date = datetime.fromisoformat(accessed)
        return f"{author}. (n.d.). {title} [{kind}]. Retrieved {date:%B} {date.day}, {date.year}, from {url}. {note}"
    return f"{author}. {title} [{kind}]. Accessed {accessed} via {note}. Original source {url}"
