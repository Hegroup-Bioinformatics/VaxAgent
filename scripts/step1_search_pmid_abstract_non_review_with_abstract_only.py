#!/usr/bin/env python3
"""Download only PubMed records that have an available abstract and are not review articles."""

from __future__ import annotations

import argparse
import csv
import logging
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path

import requests


BASE_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
MAX_PUBMED_RESULTS_PER_ESEARCH = 9999


def text_or_empty(elem: ET.Element, path: str) -> str:
    node = elem.find(path)
    return node.text.strip() if node is not None and node.text else ""


def normalize_space(value: str) -> str:
    return " ".join(value.split())


def extract_title(article: ET.Element) -> str:
    title_node = article.find("./MedlineCitation/Article/ArticleTitle")
    if title_node is None:
        return ""
    return normalize_space("".join(title_node.itertext()))


def extract_abstract(article: ET.Element) -> str:
    abstract_elem = article.find("./MedlineCitation/Article/Abstract")
    if abstract_elem is None:
        return ""

    parts: list[str] = []
    for abstract_node in abstract_elem.findall("./AbstractText"):
        label = abstract_node.attrib.get("Label")
        text = normalize_space("".join(abstract_node.itertext()))
        if not text:
            continue
        if label:
            parts.append(f"{label}: {text}")
        else:
            parts.append(text)
    return "\n".join(parts).strip()


def has_abstract(article: ET.Element) -> bool:
    return bool(extract_abstract(article))


def extract_authors(article: ET.Element) -> str:
    authors: list[str] = []
    for author in article.findall("./MedlineCitation/Article/AuthorList/Author"):
        collective = text_or_empty(author, "./CollectiveName")
        if collective:
            authors.append(collective)
            continue

        last = text_or_empty(author, "./LastName")
        fore = text_or_empty(author, "./ForeName")
        initials = text_or_empty(author, "./Initials")

        if last and fore:
            authors.append(f"{last}, {fore}")
        elif last and initials:
            authors.append(f"{last}, {initials}")
        elif last:
            authors.append(last)

    return "; ".join(authors)


def extract_journal(article: ET.Element) -> str:
    journal = article.find("./MedlineCitation/Article/Journal/Title")
    return normalize_space("".join(journal.itertext())) if journal is not None else ""


def extract_publication_date(article: ET.Element) -> str:
    pub_date = article.find("./MedlineCitation/Article/Journal/JournalIssue/PubDate")
    if pub_date is None:
        pub_date = article.find("./MedlineCitation/DateRevised")
    if pub_date is None:
        return ""
    year = text_or_empty(pub_date, "./Year")
    month = text_or_empty(pub_date, "./Month")
    day = text_or_empty(pub_date, "./Day")
    parts = [part for part in [year, month, day] if part]
    return "-".join(parts)


def parse_publication_date(value: str) -> datetime | None:
    if not value:
        return None

    for fmt in ("%Y-%b-%d", "%Y-%b", "%Y", "%Y-%m-%d", "%Y-%m"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def extract_publication_types(article: ET.Element) -> list[str]:
    publication_types: list[str] = []
    for pub_type in article.findall("./MedlineCitation/Article/PublicationTypeList/PublicationType"):
        text = normalize_space("".join(pub_type.itertext()))
        if text:
            publication_types.append(text)
    return publication_types


def search_pubmed(query: str, retmax: int = 10000, mindate: int | None = None, maxdate: int | None = None) -> tuple[list[str], int]:
    safe_retmax = min(max(int(retmax), 1), MAX_PUBMED_RESULTS_PER_ESEARCH)
    if int(retmax) != safe_retmax:
        print(
            "Warning: PubMed ESearch is capped at "
            f"{MAX_PUBMED_RESULTS_PER_ESEARCH} IDs per request. "
            f"Requested retmax={retmax} was clamped to {safe_retmax}."
        )

    params = {
        "db": "pubmed",
        "term": query,
        "retmax": safe_retmax,
        "retmode": "json",
        "sort": "relevance",
    }
    if mindate is not None:
        params["mindate"] = str(mindate)
    if maxdate is not None:
        params["maxdate"] = str(maxdate)

    response = requests.get(f"{BASE_URL}/esearch.fcgi", params=params, timeout=60)
    response.raise_for_status()
    payload = response.json()
    esr = payload.get("esearchresult", {})
    id_list = esr.get("idlist", [])
    total_count = int(esr.get("count", 0))
    return id_list, total_count


def collect_pubmed_ids_by_year(query: str, retmax: int = 9999, start_year: int = 1900, end_year: int | None = None) -> tuple[list[str], int]:
    if end_year is None:
        end_year = datetime.now().year

    _, total_count = search_pubmed(query, retmax=1)
    safe_retmax = min(max(int(retmax), 1), MAX_PUBMED_RESULTS_PER_ESEARCH)
    queue: list[tuple[int, int]] = [(start_year, end_year)]
    collected: list[str] = []
    seen: set[str] = set()

    while queue:
        begin, end = queue.pop(0)
        if begin > end:
            continue

        id_list, count = search_pubmed(query, retmax=safe_retmax, mindate=begin, maxdate=end)

        if count > safe_retmax and begin != end:
            mid = begin + (end - begin) // 2
            queue.append((begin, mid))
            queue.append((mid + 1, end))
            continue

        for pmid in id_list:
            if pmid not in seen:
                seen.add(pmid)
                collected.append(pmid)

    return collected, total_count


def fetch_abstract_available_non_review_records(id_list: list[str], chunk_size: int = 200) -> tuple[list[dict[str, str]], int, int]:
    records: list[dict[str, str]] = []
    skipped_review = 0
    skipped_missing_abstract = 0

    for i in range(0, len(id_list), chunk_size):
        ids = id_list[i : i + chunk_size]
        params = {
            "db": "pubmed",
            "id": ",".join(ids),
            "retmode": "xml",
        }
        response = requests.get(f"{BASE_URL}/efetch.fcgi", params=params, timeout=90)
        response.raise_for_status()

        root = ET.fromstring(response.text)
        for article in root.findall(".//PubmedArticle"):
            publication_types = extract_publication_types(article)
            if any("review" in pub_type.lower() for pub_type in publication_types):
                skipped_review += 1
                continue

            abstract_text = extract_abstract(article)
            if not abstract_text:
                skipped_missing_abstract += 1
                continue

            records.append(
                {
                    "PMID": text_or_empty(article, "./MedlineCitation/PMID"),
                    "Title": extract_title(article),
                    "Authors": extract_authors(article),
                    "Journal": extract_journal(article),
                    "PublicationDate": extract_publication_date(article),
                    "Abstract": abstract_text,
                    "PublicationTypes": "; ".join(publication_types),
                }
            )

        time.sleep(0.35)

    return records, skipped_review, skipped_missing_abstract


def fetch_recent_review_records(id_list: list[str], max_age_years: int = 10, chunk_size: int = 200) -> tuple[list[dict[str, str]], int]:
    cutoff = datetime.now() - timedelta(days=max_age_years * 365)
    records: list[dict[str, str]] = []
    skipped_out_of_window = 0

    for i in range(0, len(id_list), chunk_size):
        ids = id_list[i : i + chunk_size]
        params = {
            "db": "pubmed",
            "id": ",".join(ids),
            "retmode": "xml",
        }
        response = requests.get(f"{BASE_URL}/efetch.fcgi", params=params, timeout=90)
        response.raise_for_status()

        root = ET.fromstring(response.text)
        for article in root.findall(".//PubmedArticle"):
            publication_types = extract_publication_types(article)
            if not any("review" in pub_type.lower() for pub_type in publication_types):
                continue

            pub_date_str = extract_publication_date(article)
            pub_date = parse_publication_date(pub_date_str)
            if pub_date is None or pub_date < cutoff:
                skipped_out_of_window += 1
                continue

            records.append(
                {
                    "PMID": text_or_empty(article, "./MedlineCitation/PMID"),
                    "Title": extract_title(article),
                    "Authors": extract_authors(article),
                    "Journal": extract_journal(article),
                    "PublicationDate": pub_date_str,
                }
            )

        time.sleep(0.35)

    return records, skipped_out_of_window


def write_outputs(
    records: list[dict[str, str]],
    query: str,
    total_count: int,
    returned_ids: int,
    skipped_review: int,
    skipped_missing_abstract: int,
    review_records: list[dict[str, str]],
    skipped_review_out_of_window: int,
    out_dir: Path,
) -> tuple[Path, Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)

    csv_path = out_dir / "Step1_search_pmid_abstract_available_only.csv"
    review_csv_path = out_dir / "Step1_search_pmid_recent_review_10y.csv"
    summary_path = out_dir / "Step1_search_pmid_abstract_available_only_summary.txt"

    fieldnames = ["PMID", "Title", "Authors", "Journal", "PublicationDate", "Abstract"]
    with csv_path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for rec in records:
            writer.writerow({key: rec.get(key, "") for key in fieldnames})

    review_fieldnames = ["PMID", "Title", "Authors", "Journal", "PublicationDate"]
    with review_csv_path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=review_fieldnames)
        writer.writeheader()
        for rec in review_records:
            writer.writerow({key: rec.get(key, "") for key in review_fieldnames})

    with summary_path.open("w", encoding="utf-8") as handle:
        handle.write(f"Search query: {query}\n")
        handle.write(f"Search date: {time.strftime('%Y-%m-%d %H:%M:%S %Z')}\n")
        handle.write(f"Total PubMed search results before download: {total_count}\n")
        handle.write(f"PubMed IDs returned by this search request: {returned_ids}\n")
        handle.write(f"Review articles excluded: {skipped_review}\n")
        handle.write(f"Articles without abstracts excluded: {skipped_missing_abstract}\n")
        handle.write(f"Abstract-available non-review articles downloaded: {len(records)}\n")
        handle.write(f"Recent review articles within 10 years: {len(review_records)}\n")
        handle.write(f"Review articles older than 10 years excluded: {skipped_review_out_of_window}\n")
        handle.write(f"Abstract-only CSV: {csv_path.name}\n")
        handle.write(f"Recent review CSV: {review_csv_path.name}\n")
        handle.write(f"Output folder: {out_dir.name}\n")

    return csv_path, review_csv_path, summary_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Search PubMed and keep only non-review articles with a non-empty abstract."
    )
    parser.add_argument(
        "--query",
        required=True,
        help="PubMed query, e.g. 'Malaria vaccine'",
    )
    parser.add_argument(
        "--out-dir",
        default="outputs_Malaria",
        help="Output directory for the filtered CSV and summary (default: outputs_Malaria)",
    )
    parser.add_argument(
        "--log-dir",
        default="logs_Malaria",
        help="Directory for the log file (default: logs_Malaria)",
    )
    parser.add_argument(
        "--retmax",
        type=int,
        default=50,
        help="Maximum number of PubMed IDs to retrieve during search before filtering (default: 50)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum number of abstract-available non-review records to save in the final CSV (default: 20)",
    )
    parser.add_argument(
        "--review-limit",
        type=int,
        default=50,
        help="Maximum number of recent review papers to save in the separate review CSV (default: 50)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    out_dir = Path(args.out_dir)
    log_dir = Path(args.log_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    log_dir.mkdir(parents=True, exist_ok=True)

    log_path = log_dir / "step1_search_pmid_abstract_only.log"
    logging.basicConfig(
        filename=str(log_path),
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s",
        force=True,
    )
    logger = logging.getLogger(__name__)

    logger.info("Starting filtered PubMed query: %s", args.query)
    id_list, total_count = collect_pubmed_ids_by_year(
        args.query,
        retmax=max(1, min(args.retmax, MAX_PUBMED_RESULTS_PER_ESEARCH)),
    )

    if not id_list:
        empty_csv = out_dir / "Step1_search_pmid_abstract_available_only.csv"
        empty_review_csv = out_dir / "Step1_search_pmid_recent_review_10y.csv"
        empty_summary = out_dir / "Step1_search_pmid_abstract_available_only_summary.txt"
        with empty_csv.open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(handle, fieldnames=["PMID", "Title", "Authors", "Journal", "PublicationDate", "Abstract"])
            writer.writeheader()
        with empty_review_csv.open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(handle, fieldnames=["PMID", "Title", "Authors", "Journal", "PublicationDate"])
            writer.writeheader()
        empty_summary.write_text(
            f"Search query: {args.query}\n"
            f"Search date: {time.strftime('%Y-%m-%d %H:%M:%S %Z')}\n"
            f"Total PubMed search results before download: 0\n"
            f"PubMed IDs returned by this search request: 0\n"
            f"Review articles excluded: 0\n"
            f"Articles without abstracts excluded: 0\n"
            f"Abstract-available non-review articles downloaded: 0\n"
            f"Recent review articles within 10 years: 0\n",
            encoding="utf-8",
        )
        logger.warning("No PubMed results found for query: %s", args.query)
        print("No results found for the query.")
        print(f"Wrote empty non-review CSV: {empty_csv.resolve()}")
        print(f"Wrote empty recent review CSV: {empty_review_csv.resolve()}")
        print(f"Wrote summary: {empty_summary.resolve()}")
        print(f"Log file: {log_path.resolve()}")
        return

    records, skipped_review, skipped_missing_abstract = fetch_abstract_available_non_review_records(id_list)
    records = records[: args.limit]

    review_records, skipped_review_out_of_window = fetch_recent_review_records(id_list)
    review_records = review_records[: args.review_limit]

    csv_path, review_csv_path, summary_path = write_outputs(
        records,
        args.query,
        total_count,
        len(id_list),
        skipped_review,
        skipped_missing_abstract,
        review_records,
        skipped_review_out_of_window,
        out_dir,
    )
    logger.info(
        "Search total_count=%s returned_by_search=%s saved=%s review_excluded=%s missing_abstract=%s recent_review_saved=%s",
        total_count,
        len(id_list),
        len(records),
        skipped_review,
        skipped_missing_abstract,
        len(review_records),
    )

    print(f"Total PubMed results before download: {total_count}")
    print(f"PubMed IDs returned by this search request: {len(id_list)}")
    print(f"Review articles excluded: {skipped_review}")
    print(f"Articles without abstracts excluded: {skipped_missing_abstract}")
    print(f"Abstract-available non-review articles saved: {len(records)}")
    print(f"Recent review articles within 10 years saved: {len(review_records)}")
    print(f"Non-review CSV output: {csv_path.resolve()}")
    print(f"Recent review CSV output: {review_csv_path.resolve()}")
    print(f"Summary output: {summary_path.resolve()}")
    print(f"Log file: {log_path.resolve()}")


if __name__ == "__main__":
    main()
