"""Builds company_profiles (topic weights + difficulty mix per company) from the liquidslr
company-wise lists. Only aggregates are stored: no problem titles or text.

Usage:
  uv run python scripts/import_company_profiles.py \
      path/to/liquidslr-company-problems.csv path/to/liquidslr-problems.json

The source repo has no license, so its files are not committed here; keep your own copy.
"""

import csv
import json
import sys
from collections import defaultdict

from app.db import SessionLocal
from app.exercises import company_key
from app.models import CompanyProfile

SOURCE = "github.com/liquidslr/leetcode-company-wise-problems (aggregated)"


def main(csv_path: str, problems_path: str) -> None:
    problems = {p["slug"]: p for p in json.load(open(problems_path))}
    topics: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    diff: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    names: dict[str, str] = {}
    for row in csv.DictReader(open(csv_path)):
        p = problems.get(row["slug"])
        if not p:
            continue
        # Recent asks count more: last 6 months double.
        w = float(row["freq_all"] or 0) or 1.0
        if row["freq_6m"] or row["freq_3m"] or row["freq_30d"]:
            w *= 2
        key = company_key(row["company"])
        names.setdefault(key, row["company"])
        diff[key][p["difficulty"].lower()] += w
        for t in p["topics"] or []:
            topics[key][t] += w
    with SessionLocal() as db:
        for key, tw in topics.items():
            total_t, total_d = sum(tw.values()), sum(diff[key].values())
            prof = db.get(CompanyProfile, key) or CompanyProfile(key=key)
            prof.name = names[key]
            prof.topics = {t: round(v / total_t, 4) for t, v in sorted(tw.items(), key=lambda kv: -kv[1])[:25]}
            prof.difficulty = {d: round(v / total_d, 3) for d, v in diff[key].items()}
            prof.source = SOURCE
            db.add(prof)
        db.commit()
    print(f"imported {len(topics)} company profiles")


if __name__ == "__main__":
    main(*sys.argv[1:3])
