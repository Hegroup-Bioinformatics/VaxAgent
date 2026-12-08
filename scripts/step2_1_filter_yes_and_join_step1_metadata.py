#!/usr/bin/env python3
"""Join Step 2 yes-classified records with Step 1 abstract metadata.

This script keeps only rows labeled as Yes from the Step 2 classification CSV,
removes the decision column, and adds the abstract text plus publication date from
Step 1's downloaded PubMed CSV using the PMID as the join key.
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Filter Step 2 yes-classified records and enrich them with Step 1 abstract metadata."
    )
    parser.add_argument(
        "--step2",
        type=Path,
        default=Path("outputs_Malaria/Step2.1_vaccine_classification.csv"),
        help="Step 2 classification CSV.",
    )
    parser.add_argument(
        "--step1",
        type=Path,
        default=Path("outputs_Malaria/Step1_search_pmid_abstract_non_review.csv"),
        help="Step 1 downloaded abstract CSV used to enrich the output.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("outputs_Malaria/step2.1_vaccine_classification_yes_with_abstract_and_date_sorted_utf8.csv"),
        help="Output CSV path.",
    )
    parser.add_argument(
        "--decision-column",
        default="Malaria vaccine decision",
        help="Step 2 column containing the Yes/No/Not sure values.",
    )
    parser.add_argument(
        "--decision-value",
        default="Yes",
        help="Value to keep from the decision column.",
    )
    return parser.parse_args()


def load_step1_by_pmid(csv_path: Path) -> dict[str, dict[str, str]]:
    with csv_path.open("r", newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        rows = {}
        for row in reader:
            pmid = str(row.get("PMID", "")).strip()
            if not pmid:
                continue
            rows[pmid] = {
                "PMID": pmid,
                "Title": str(row.get("Title", "")).strip(),
                "Abstract": str(row.get("Abstract", "")).strip(),
                "PublicationDate": str(row.get("PublicationDate", "")).strip(),
            }
        return rows


def parse_publication_date(value: str) -> datetime:
    value = (value or "").strip()
    if not value:
        return datetime.min
    for fmt in ("%Y-%m-%d", "%Y-%b-%d", "%Y-%b", "%Y"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    for fmt in ("%Y-%m", "%Y"):
        try:
            return datetime.strptime(value[:len(fmt)], fmt)
        except ValueError:
            continue
    return datetime.min


def main() -> None:
    args = parse_args()
    step2_input = args.step2
    step1_input = args.step1
    output_path = args.output
    output_path.parent.mkdir(parents=True, exist_ok=True)

    step1_lookup = load_step1_by_pmid(step1_input)

    kept_rows = []
    with step2_input.open("r", newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames or []
        if args.decision_column not in fieldnames:
            raise ValueError(
                f"Decision column '{args.decision_column}' not found in {step2_input}. "
                f"Available columns: {fieldnames}"
            )

        for row in reader:
            if str(row.get(args.decision_column, "")).strip() != args.decision_value:
                continue
            pmid = str(row.get("PMID", "")).strip()
            title = str(row.get("Title", "")).strip()
            reason = str(row.get("Reason", "")).strip()
            metadata = step1_lookup.get(pmid, {})
            kept_rows.append(
                {
                    "PMID": pmid,
                    "Title": title or metadata.get("Title", ""),
                    "Reason": reason,
                    "Abstract": metadata.get("Abstract", ""),
                    "PublicationDate": metadata.get("PublicationDate", ""),
                }
            )

    kept_rows.sort(key=lambda row: parse_publication_date(row.get("PublicationDate", "")), reverse=True)

    with output_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["PMID", "Title", "Reason", "Abstract", "PublicationDate"],
        )
        writer.writeheader()
        writer.writerows(kept_rows)

    print(f"Input Step 2 CSV: {step2_input}")
    print(f"Input Step 1 CSV: {step1_input}")
    print(f"Output CSV: {output_path}")
    print(f"Rows kept: {len(kept_rows)}")


if __name__ == "__main__":
    main()
