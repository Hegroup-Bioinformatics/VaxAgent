#!/usr/bin/env python3
"""Run parallel malaria vaccine classification across abstracts using the UMICH GPT Toolkit API."""

from __future__ import annotations

import argparse
import csv
import os
import re
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from dotenv import load_dotenv
from openai import APIError, OpenAI, RateLimitError


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INPUT = ROOT / "outputs_Malaria" / "Step1_search_pmid_abstract_non_review.csv"
DEFAULT_OUTPUT = ROOT / "outputs_Malaria" / "Step2.1_vaccine_classification.csv"
PROMPT_TEMPLATE = ROOT / "prompts" / "Step2.1_vaccine-classification_prompt.txt"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Classify malaria-related PubMed abstracts for vaccine studies.")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT, help="CSV of PubMed records to classify.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="Output CSV path.")
    parser.add_argument("--prompt", type=Path, default=PROMPT_TEMPLATE, help="Classification prompt template file.")
    parser.add_argument("--pathogen", default="Plasmodium", help="Pathogen name to insert into the prompt.")
    parser.add_argument("--disease", default="Malaria", help="Disease name to insert into the prompt.")
    parser.add_argument("--workers", type=int, default=6, help="Number of worker processes to run concurrently.")
    parser.add_argument("--start", type=int, default=0, help="Index to start classification from in the input CSV.")
    parser.add_argument("--limit", type=int, default=0, help="Only classify N rows starting from --start (0 = all).")
    return parser.parse_args()


def load_env() -> None:
    load_dotenv(ROOT / ".env")
    if not os.getenv("OPENAI_API_KEY"):
        raise RuntimeError("OPENAI_API_KEY is not set in .env")
    if not os.getenv("OPENAI_API_BASE"):
        os.environ["OPENAI_API_BASE"] = "https://api.toolkit.umgpt.umich.edu/v1"


def build_prompt(prompt_path: Path, pathogen: str, disease: str) -> str:
    text = prompt_path.read_text(encoding="utf-8")
    text = text.replace("[Pathogen]", pathogen).replace("[Disease]", disease)
    return text.strip()


def parse_decision(response_text: str, disease: str) -> tuple[str, str]:
    decision_match = re.search(rf"{re.escape(disease)} vaccine\s*:\s*(Yes|No|Not sure)", response_text, flags=re.IGNORECASE)
    if not decision_match:
        decision = "Not sure"
    else:
        decision = decision_match.group(1).strip().capitalize()
        if decision.lower() == "not sure":
            decision = "Not sure"
    reason_match = re.search(r"Reason\s*:\s*(.*)", response_text, flags=re.IGNORECASE | re.DOTALL)
    reason = reason_match.group(1).strip() if reason_match else ""
    return decision, reason


def classify_one(record: dict[str, str], disease: str, prompt_text: str) -> dict[str, str]:
    pmid = str(record.get("PMID", "")).strip()
    title = str(record.get("Title", "")).strip()
    abstract = str(record.get("Abstract", "")).strip()
    user_text = f"PMID: {pmid}\nTitle: {title}\nAbstract: {abstract}\n"

    client = OpenAI(
        api_key=os.environ["OPENAI_API_KEY"],
        base_url=os.environ.get("OPENAI_API_BASE", "https://api.toolkit.umgpt.umich.edu/v1"),
    )

    response_text = ""
    for attempt in range(1, 5):
        try:
            response = client.chat.completions.create(
                model=os.environ.get("MODEL", "gpt-4o-mini"),
                messages=[
                    {"role": "system", "content": prompt_text},
                    {"role": "user", "content": user_text},
                ],
                temperature=0,
                max_tokens=300,
            )
            response_text = response.choices[0].message.content or ""
            break
        except RateLimitError:
            if attempt == 4:
                response_text = f"{disease} vaccine: Not sure\nReason: Rate limit reached after retries."
                break
            time.sleep(10 * attempt)
        except APIError as exc:
            if attempt == 4:
                response_text = f"{disease} vaccine: Not sure\nReason: API error after retries: {exc}"
                break
            time.sleep(5 * attempt)
        except Exception as exc:  # pragma: no cover - fallback for unexpected API issues
            if attempt == 4:
                response_text = f"{disease} vaccine: Not sure\nReason: Unhandled error after retries: {exc}"
                break
            time.sleep(5 * attempt)

    decision, reason = parse_decision(response_text, disease)

    return {
        "PMID": pmid,
        "Title": title,
        "Malaria vaccine decision": decision,
        "Reason": reason,
    }


def worker_task(args: tuple[dict[str, str], str, str]) -> dict[str, str]:
    record, prompt_text, disease = args
    return classify_one(record, disease, prompt_text)


def read_rows(input_path: Path, start: int = 0, limit: int = 0) -> list[dict[str, str]]:
    with input_path.open("r", newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
    if start < 0:
        start = 0
    if start > 0:
        rows = rows[start:]
    if limit and limit > 0:
        rows = rows[:limit]
    return rows


def run_batch(input_path: Path, output_path: Path, prompt_template: Path, pathogen: str, disease: str, workers: int, start: int, limit: int) -> None:
    load_env()
    prompt_text = build_prompt(prompt_template, pathogen, disease)
    rows = read_rows(input_path, start=start, limit=limit)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        with output_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=["PMID", "Title", "Malaria vaccine decision", "Reason"])
            writer.writeheader()
        return

    with ProcessPoolExecutor(max_workers=max(1, workers)) as executor:
        args_list = [(row, prompt_text, disease) for row in rows]
        results = list(executor.map(worker_task, args_list))

    with output_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["PMID", "Title", "Malaria vaccine decision", "Reason"])
        writer.writeheader()
        writer.writerows(results)

    print(f"Wrote {len(results)} records to {output_path}")


def main() -> None:
    args = parse_args()
    try:
        run_batch(
            input_path=args.input,
            output_path=args.output,
            prompt_template=args.prompt,
            pathogen=args.pathogen,
            disease=args.disease,
            workers=args.workers,
            start=args.start,
            limit=args.limit,
        )
    except Exception as exc:  # pragma: no cover - command-line fallback
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
