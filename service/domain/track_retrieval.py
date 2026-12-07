"""Recall audio-description tracks from edition, regional license and edition-duration postings."""
from collections import defaultdict
import re

from . import availability, catalog, shortlist

REQUIRED = ("fingerprint", "title_key", "seconds", "territory", "languages")
OPTIONAL = ("allow_timing_fallback", "limit")
EXCLUSIVE = False
FINGERPRINT = re.compile(r"[a-f0-9]{16}\Z")
FIELD_NAMES = ("id", "fingerprints", "title_key", "seconds", "language", "territories", "license_from",
               "license_to", "sync_certified", "quality")


def fingerprint(value):
    if not isinstance(value, str) or FINGERPRINT.fullmatch(value.lower()) is None:
        raise ValueError("fingerprint must be a 16-digit hexadecimal edition signature")
    return value.lower()


def boolean(value, name):
    if type(value) is not bool:
        raise ValueError(f"{name} must be true or false")
    return value


def locale(value):
    zone = catalog.identifier(value, "territory").upper()
    if len(zone) != 2 or not zone.isalpha() or not zone.isascii():
        raise ValueError("Use a two-letter distribution territory")
    return zone


def normalize(row):
    catalog.exact(row, FIELD_NAMES)
    raw = row["fingerprints"]
    if not isinstance(raw, list) or not 1 <= len(raw) <= 12:
        raise ValueError("fingerprints must contain 1 to 12 edition signatures")
    signatures = sorted({fingerprint(item) for item in raw})
    if len(signatures) != len(raw):
        raise ValueError("Duplicate edition signatures after case normalization")
    territories = [locale(item) for item in catalog.words(row["territories"], "territories", 40)]
    license_window = availability.window(row["license_from"], row["license_to"])
    return {"id": catalog.identifier(row["id"], "id"), "fingerprints": signatures,
            "title_key": catalog.identifier(row["title_key"], "title_key").lower(),
            "seconds": catalog.integer(row["seconds"], "seconds", 240, 48000),
            "language": catalog.identifier(row["language"], "language").lower(), "territories": territories,
            "license_from": license_window.start, "license_to": license_window.end,
            "sync_certified": boolean(row["sync_certified"], "sync_certified"),
            "quality": catalog.integer(row["quality"], "quality", 0, 100)}


def query(data):
    raw_languages = data["languages"]
    catalog.words(raw_languages, "languages", 8)
    return {"fingerprint": fingerprint(data["fingerprint"]),
            "title_key": catalog.identifier(data["title_key"], "title_key").lower(),
            "seconds": catalog.integer(data["seconds"], "seconds", 240, 48000), "territory": locale(data["territory"]),
            "languages": [language.casefold() for language in raw_languages],
            "allow_timing_fallback": boolean(data.get("allow_timing_fallback", False), "allow_timing_fallback"),
            "limit": catalog.integer(data.get("limit", 5), "limit", 1, 12)}


def exclude(row, request, span, as_of):
    if row["title_key"] != request["title_key"]:
        return "different_title"
    if request["territory"] not in row["territories"]:
        return "territorial_rights"
    if not row["license_from"] <= span.start < span.end <= row["license_to"]:
        return "license_window"
    if row["language"] not in request["languages"]:
        return "language_unavailable"
    return None


def postings(rows):
    signatures = defaultdict(list)
    runtimes = defaultdict(list)
    for row in rows:
        for code in row["fingerprints"]:
            signatures[code].append(row)
        if row["sync_certified"]:
            runtimes[(row["title_key"], row["seconds"])].append(row)
    return signatures, runtimes


def recall(rows, request):
    signatures, runtimes = postings(rows)
    direct = {row["id"]: row for row in signatures.get(request["fingerprint"], [])}
    compatible_cut = {}
    if request["allow_timing_fallback"]:
        for runtime in range(request["seconds"] - 1, request["seconds"] + 2):
            for row in runtimes.get((request["title_key"], runtime), []):
                if row["id"] in direct:
                    continue
                compatible_cut[row["id"]] = row
    return direct, compatible_cut


LANGUAGE_TIER = 1000  # One step of requested-language preference outweighs route and quality below.


def rank(rows, request, span, as_of):
    direct, alternative = recall(rows, request)
    options = []
    preferred = {language: n for n, language in enumerate(request["languages"])}
    for matches, route in ((direct, "fingerprint"), (alternative, "timing_review")):
        for row in matches.values():
            delta = abs(row["seconds"] - request["seconds"])
            if route == "fingerprint" and delta > 2:
                continue  # An exact hash with suspect duration may come from an incorrectly labeled edition.
            signal = (row["quality"] + 1) * (2 if route == "fingerprint" else 1)
            # The request lists languages in the screening's preference order, so a more preferred language
            # outranks identity route; within one language a verified cut fingerprint still outranks timing review.
            tier = len(request["languages"]) - preferred[row["language"]]
            score = tier * LANGUAGE_TIER + (500 if route == "fingerprint" else 0) + signal - delta * 5
            evidence = {"route": route, "language": row["language"], "territory": request["territory"],
                        "duration_delta_seconds": delta, "license_end": row["license_to"],
                        "manual_sync_check": route != "fingerprint", "requested_fingerprint": request["fingerprint"]}
            options.append(shortlist.option(row["id"], [row["id"]], score, evidence, expiry=row["license_to"]))
    return sorted(options, key=lambda item: (-item["score"], item["id"]))[:request["limit"]]


def license_report(db, data):
    catalog.exact(data, ("territory", "start_at", "end_at"))
    zone = locale(data["territory"])
    span = availability.window(data["start_at"], data["end_at"])
    active = catalog.current(db)
    counts = defaultdict(lambda: {"entitled": 0, "partial_window": 0})
    for row in catalog.records(db, active["revision"]):
        if zone not in row["territories"]:
            continue
        summary = counts[row["language"]]
        if row["license_from"] <= span.start and span.end <= row["license_to"]:
            summary["entitled"] += 1
        elif row["license_from"] < span.end and row["license_to"] > span.start:
            summary["partial_window"] += 1
    return active | {"territory": zone, "by_language": dict(counts)}


ACTIONS = {"summarize-track-entitlements": license_report}


def reconcile_edition(db, data):
    catalog.exact(data, ("fingerprint", "seconds"))
    code = fingerprint(data["fingerprint"])
    runtime = catalog.integer(data["seconds"], "seconds", 240, 48000)
    active = catalog.current(db)
    signatures, unused = postings(catalog.records(db, active["revision"]))
    matches = signatures.get(code, [])
    aligned, drift = [], []
    titles = set()
    for row in matches:
        titles.add(row["title_key"])
        delta = row["seconds"] - runtime
        item = {"id": row["id"], "title_key": row["title_key"], "delta_seconds": delta}
        (aligned if abs(delta) <= 2 else drift).append(item)
    return active | {"fingerprint": code, "aligned": aligned, "duration_disagreements": drift,
                     "title_collision": len(titles) > 1}


ACTIONS["reconcile-edition-fingerprint"] = reconcile_edition


def attest(option, data):
    if not option["evidence"]["manual_sync_check"]:
        return {}
    details = data.get("attestation")
    if details is None:
        raise ValueError("A timing fallback requires a manual sync attestation for the target edition")
    catalog.exact(details, ("reviewer", "fingerprint", "aligned"))
    reviewer = catalog.identifier(details["reviewer"], "reviewer")
    if not boolean(details["aligned"], "aligned"):
        raise ValueError("A timing fallback requires positive manual alignment")
    if fingerprint(details["fingerprint"]) != option["evidence"]["requested_fingerprint"]:
        raise ValueError("The alignment review concerns a different target edition")
    return {"sync_review": {"reviewer": reviewer, "fingerprint": details["fingerprint"].lower()}}
