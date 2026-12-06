#!/usr/bin/env python3
"""Extract structured vaccine evidence from the yes-filtered Step 2.1 output.

Example:
    .venv/bin/python scripts/step2_2_extract_vaccine_data.py \
        --input outputs_Malaria/step2.1_vaccine_classification_yes_with_abstract_and_date_sorted_utf8.csv \
        --limit 20 \
        --output outputs_Malaria/step2.2_vaccine_extraction_test_20.xlsx
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv
from openai import APIError, OpenAI, RateLimitError
from openpyxl import Workbook
from openpyxl.styles import Font

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INPUT = ROOT / "outputs_Malaria" / "step2.1_vaccine_classification_yes_with_abstract_and_date_sorted_utf8.csv"
DEFAULT_PROMPT = ROOT / "prompts" / "Step2.2_vaccine-extraction_prompt.txt"
DEFAULT_OUTPUT = ROOT / "outputs_Malaria" / "step2.2_vaccine_extraction_test_20.xlsx"

FIELDS = [
    "Num",
    "PMID",
    "Title",
    "Abstract",
    "Extracted Vaccine Name",
    "Proposed Vaccine Name",
    "Combination Vaccine",
    "Vaccine Type",
    "Pathogen",
    "Antigen",
    "Vaccine Formulation",
    "Adjuvant",
    "Target Vaccine Recipient or Host",
    "Lab Model or Cell",
    "Vaccine Development Stage",
    "Experiment Used to Investigate the Vaccine",
    "Vaccine Efficacy",
    "Immune Response",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Extract structured vaccine data from Step 2.1 yes-classified abstracts.")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT, help="Input CSV containing PMID, Title, Abstract, and PublicationDate.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="Output Excel workbook path.")
    parser.add_argument("--prompt", type=Path, default=DEFAULT_PROMPT, help="Prompt template file.")
    parser.add_argument("--limit", type=int, default=20, help="Process only the first N rows (0 = all).")
    parser.add_argument("--workers", type=int, default=4, help="Number of concurrent API workers to use.")
    parser.add_argument("--model", default=None, help="Model override. Defaults to .env MODEL or gpt-4o-mini.")
    return parser.parse_args()


def load_env() -> None:
    load_dotenv(ROOT / ".env")
    if not os.getenv("OPENAI_API_KEY"):
        raise RuntimeError("OPENAI_API_KEY is not set in .env")
    if not os.getenv("OPENAI_API_BASE"):
        os.environ["OPENAI_API_BASE"] = "https://api.toolkit.umgpt.umich.edu/v1"


def read_rows(input_path: Path, limit: int = 0) -> list[dict[str, str]]:
    with input_path.open("r", newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
    if limit and limit > 0:
        rows = rows[:limit]
    return rows


def extract_prompt_text(prompt_path: Path) -> str:
    return prompt_path.read_text(encoding="utf-8").strip()


def build_user_message(row: dict[str, str]) -> str:
    pmid = str(row.get("PMID", "")).strip()
    title = str(row.get("Title", "")).strip()
    abstract = str(row.get("Abstract", "")).strip()
    return (
        "Only extract vaccines explicitly targeting Plasmodium or malaria. "
        "Do not include papers that are not a vaccine study, do not include empty records, "
        "and do not include unrelated diseases or pathogens. "
        "If a paper has no clear Plasmodium/malaria vaccine, return no vaccine record. "
        "If multiple distinct vaccines are described, return one separate row per vaccine.\n\n"
        f"PMID: {pmid}\nTitle: {title}\nAbstract: {abstract}\n"
    )


def call_llm(prompt_text: str, user_text: str, model_name: str) -> str:
    client = OpenAI(
        api_key=os.environ["OPENAI_API_KEY"],
        base_url=os.environ.get("OPENAI_API_BASE", "https://api.toolkit.umgpt.umich.edu/v1"),
    )

    for attempt in range(1, 5):
        try:
            response = client.chat.completions.create(
                model=model_name,
                messages=[
                    {"role": "system", "content": prompt_text},
                    {"role": "user", "content": user_text},
                ],
                temperature=0,
                max_tokens=2000,
            )
            content = response.choices[0].message.content or ""
            return content.strip()
        except RateLimitError:
            if attempt == 4:
                raise
            time_wait = 10 * attempt
            print(f"Rate limit reached, retrying in {time_wait}s (attempt {attempt}/4)", file=sys.stderr)
            import time
            time.sleep(time_wait)
        except APIError as exc:
            if attempt == 4:
                raise
            print(f"API error: {exc}; retrying (attempt {attempt}/4)", file=sys.stderr)
            import time
            time.sleep(5 * attempt)
        except Exception as exc:  # pragma: no cover - unexpected fallback
            if attempt == 4:
                raise
            print(f"Unhandled error: {exc}; retrying (attempt {attempt}/4)", file=sys.stderr)
            import time
            time.sleep(5 * attempt)

    return ""


def parse_block(raw_text: str) -> list[dict[str, str]]:
    raw_text = raw_text.strip()
    if not raw_text:
        return []

    blocks: list[str] = []
    current: list[str] = []
    for line in raw_text.splitlines():
        stripped = line.strip()
        if not stripped:
            if current:
                blocks.append("\n".join(current))
                current = []
            continue
        if re.match(r"^\s*(?:Num|PMID|Title|Extracted Vaccine Name|Proposed Vaccine Name|Combination Vaccine|Vaccine Type|Pathogen|Antigen|Gene or Protein Antigen|Vaccine Formulation|Adjuvant|Target Vaccine Recipient or Host|Lab Model or Cell|Vaccine Development Stage|Experiment Used to Investigate the Vaccine|Vaccine Efficacy|Immune Response|Vaccine Introduction)\s*:", stripped, flags=re.IGNORECASE):
            if current:
                blocks.append("\n".join(current))
                current = []
        current.append(stripped)
    if current:
        blocks.append("\n".join(current))

    parsed_rows: list[dict[str, str]] = []
    for block in blocks:
        if not block.strip():
            continue
        entry: dict[str, str] = {}
        for line in block.splitlines():
            candidate = line.strip()
            candidate = re.sub(r"^[-*•]\s*", "", candidate)
            candidate = re.sub(r"^[\"']+|[\"']+$", "", candidate)
            match = re.match(r"^([A-Za-z0-9 /()&+-]+?)\s*:\s*(.*)$", candidate)
            if not match:
                continue
            key = match.group(1).strip()
            value = match.group(2).strip()
            if key.lower() == "num":
                entry["Num"] = value
            elif key.lower() == "pmid":
                entry["PMID"] = value
            elif key.lower() == "title":
                entry["Title"] = value
            else:
                entry[key] = value
        if entry:
            parsed_rows.append(entry)

    # Some models return one block with only a few labels at the start and then free text. Recover by
    # extracting explicit labels from the original raw text as a last resort.
    if not parsed_rows:
        for match in re.finditer(r"([A-Za-z0-9 /()&+-]+?)\s*:\s*(.*?)(?=\n[A-Za-z0-9 /()&+-]+?:|$)", raw_text, flags=re.DOTALL):
            key = match.group(1).strip()
            val = match.group(2).strip()
            if key:
                if 'Num' not in key and 'PMID' not in key and 'Title' not in key and len(key) < 60:
                    pass
                if key.lower() == 'num':
                    value = val.strip()
                elif key.lower() == 'pmid':
                    value = val.strip()
                elif key.lower() == 'title':
                    value = val.strip()
                else:
                    value = val.strip()
                if not parsed_rows:
                    parsed_rows.append({key: value})
                else:
                    parsed_rows[-1][key] = value

    return parsed_rows


def normalize_field_value(key: str, value: str) -> str:
    text = str(value or "").strip().strip('"\'')
    if not text:
        return "Not reported"
    if re.fullmatch(r"not\s*reported", text, flags=re.I):
        return "Not reported"
    if text.upper() in {"NOT_REPORTED", "N/A", "NONE", "NULL"}:
        return "Not reported"
    if '->' in text:
        text = text.split('->', 1)[1].strip()
    text = text.rstrip('.,;')
    if key == "Combination Vaccine":
        lowered = text.lower()
        if "multivalent" in lowered:
            return "multivalent"
        if "combination" in lowered:
            return "combination"
        if "no" in lowered or "not applicable" in lowered or "none" in lowered:
            return "no"
        if "[" in text and "]" in text:
            content = text[text.find('[') + 1:text.rfind(']')]
            options = [part.strip() for part in content.split('|')]
            for opt in reversed(options):
                if opt.lower() in {"combination", "multivalent", "no"}:
                    return opt.lower()
        return "no"
    return text


def clean_text_fragment(value: str | None) -> str:
    text = str(value or "").strip().strip('"\'')
    if not text:
        return ""
    lowered = text.lower()
    if re.fullmatch(r"not\s*reported", lowered):
        return ""
    if lowered in {"n/a", "none", "null", "this", "that", "it", "p.", "p"}:
        return ""
    return text


def is_generic_adjuvant_value(value: str | None) -> bool:
    text = clean_text_fragment(value)
    if not text:
        return True
    token = text.strip().lower().strip(". ,;:()[]{}")
    generic_tokens = {"not_reported", "n/a", "none", "null", "malaria", "vaccine", "antigen", "antigens", "complex"}
    if token in generic_tokens:
        return True
    return False


def is_generic_antigen_value(value: str | None) -> bool:
    text = clean_text_fragment(value)
    if not text:
        return True
    token = text.strip().lower().strip(". ,;:()[]{}")
    generic_tokens = {
        "the", "both", "either", "this", "that", "it", "p", "p.", "not_reported", "n/a", "none", "null",
        "malaria", "antigen", "antigens", "vaccine", "vaccines", "complex", "candidate", "candidates",
        "protein", "proteins", "component", "components", "study", "results", "data",
        "bivalent", "multiple", "of", "trap"
    }
    if token in generic_tokens:
        return True
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        if word in generic_tokens:
            return True
    return False


def is_meaningful_vaccine_row(row: dict[str, str], title: str = "", abstract: str = "") -> bool:
    text_parts = [
        row.get("Extracted Vaccine Name", ""),
        row.get("Proposed Vaccine Name", ""),
        row.get("Vaccine Type", ""),
        row.get("Pathogen", ""),
        row.get("Antigen", ""),
        row.get("Vaccine Development Stage", ""),
        row.get("Experiment Used to Investigate the Vaccine", ""),
        row.get("Vaccine Efficacy", ""),
        row.get("Immune Response", ""),
        title,
        abstract,
    ]
    combined = " ".join(part for part in text_parts if part).lower()
    if not combined:
        return False
    if "vaccine" not in combined and "vaccination" not in combined and "immunization" not in combined:
        return False
    if "plasmodium" not in combined and "malaria" not in combined:
        return False
    return any(part.strip() for part in [
        row.get("Extracted Vaccine Name", ""),
        row.get("Proposed Vaccine Name", ""),
        row.get("Vaccine Type", ""),
        row.get("Antigen", ""),
        row.get("Pathogen", ""),
    ])


def row_quality_score(row: dict[str, str], title: str) -> int:
    score = 0
    title_l = title.lower()
    for key in ["Extracted Vaccine Name", "Proposed Vaccine Name"]:
        value = str(row.get(key, "") or "").strip()
        if value:
            score += 25
    for key in ["Pathogen", "Antigen", "Gene or Protein Antigen", "Vaccine Type"]:
        value = str(row.get(key, "") or "").strip()
        if value:
            score += 10
    for field in [
        row.get("Extracted Vaccine Name", ""),
        row.get("Proposed Vaccine Name", ""),
        row.get("Pathogen", ""),
        row.get("Antigen", ""),
    ]:
        text = str(field or "").lower()
        if title_l and text and text in title_l:
            score += 30
        if "plasmodium" in text and "plasmodium" in title_l:
            score += 40
        if "malaria" in text and "malaria" in title_l:
            score += 40
        if "plasmodium berghei" in text and "plasmodium vivax" in title_l:
            score -= 80
        if "plasmodium vivax" in text and "plasmodium berghei" in title_l:
            score -= 80
    if row.get("Vaccine Type"):
        score += 5
    return score


def row_specificity_score(row: dict[str, str]) -> int:
    score = 0
    extracted_name = clean_text_fragment(row.get("Extracted Vaccine Name"))
    proposed_name = clean_text_fragment(row.get("Proposed Vaccine Name"))
    antigen = clean_text_fragment(row.get("Antigen"))
    pathogen = clean_text_fragment(row.get("Pathogen"))
    vaccine_type = clean_text_fragment(row.get("Vaccine Type"))
    adjuvant = clean_text_fragment(row.get("Adjuvant"))

    if extracted_name and not extracted_name.lower().startswith("not reported"):
        score += 60
        if any(token in extracted_name.lower() for token in ["fmp013", "alfq", "rts", "s/", "/as", "pvs25", "pvcsp", "e140"]):
            score += 30
    if proposed_name and not proposed_name.lower().startswith("not reported"):
        score += 20
    if antigen and not antigen.lower().startswith("not reported"):
        score += 15
    if pathogen and not pathogen.lower().startswith("not reported"):
        score += 10
    if vaccine_type and not vaccine_type.lower().startswith("not reported"):
        score += 10
    if adjuvant and not adjuvant.lower().startswith("not reported"):
        score += 5
    if extracted_name and extracted_name.lower() in {"vaccine", "malaria vaccine", "plasmodium vaccine", "not reported"}:
        score -= 50
    if proposed_name and proposed_name.lower() in {"not reported", "vaccine", "malaria vaccine", "plasmodium vaccine"}:
        score -= 30
    if row.get("Experiment Used to Investigate the Vaccine") and row.get("Experiment Used to Investigate the Vaccine").lower() != "not reported":
        score += 5
    return score


def dedupe_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    groups: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        pmid = str(row.get("PMID", "")).strip()
        if not pmid:
            continue
        if not is_meaningful_vaccine_row(row, row.get("Title", ""), ""):
            continue
        groups.setdefault(pmid, []).append(row)

    deduped: list[dict[str, str]] = []
    for pmid, group in groups.items():
        if len(group) == 1:
            deduped.append(group[0])
            continue
        best = max(group, key=row_specificity_score)
        deduped.append(best)
    return deduped


def build_proposed_name(row: dict[str, str]) -> str:
    pathogen = clean_text_fragment(row.get("Pathogen"))
    if not pathogen:
        pathogen = "Plasmodium"
    vaccine_type = clean_text_fragment(row.get("Vaccine Type"))
    antigen = (
        clean_text_fragment(row.get("Antigen"))
        or clean_text_fragment(row.get("Gene or Protein Antigen"))
        or clean_text_fragment(row.get("Extracted Vaccine Name"))
        or clean_text_fragment(row.get("Proposed Vaccine Name"))
    )
    if is_generic_antigen_value(antigen):
        antigen = ""
    adjuvant = clean_text_fragment(row.get("Adjuvant"))
    if is_generic_adjuvant_value(adjuvant):
        adjuvant = ""
    if not pathogen and not vaccine_type and not antigen:
        return "Not reported"

    # Follow prompt formula exactly.
    if vaccine_type and "live attenuated" in vaccine_type.lower():
        if antigen:
            candidate = f"live attenuated {pathogen} {antigen} vaccine"
        else:
            candidate = f"live attenuated {pathogen} vaccine"
    elif vaccine_type and "inactivated" in vaccine_type.lower():
        candidate = f"inactivated {pathogen} vaccine"
    elif antigen and vaccine_type:
        candidate = f"{pathogen} {antigen} {vaccine_type}"
    elif vaccine_type:
        candidate = f"{pathogen} {vaccine_type}"
    elif antigen:
        candidate = f"{pathogen} {antigen} vaccine"
    else:
        candidate = f"{pathogen} vaccine"

    if adjuvant:
        candidate = f"{candidate} with {adjuvant}"
    candidate = re.sub(r"\s+", " ", candidate).strip()
    if candidate.lower().startswith(f"{pathogen.lower()} {pathogen.lower()} "):
        candidate = candidate.replace(f"{pathogen} {pathogen} ", f"{pathogen} ", 1)
    return candidate.strip()


def extract_experiment_sentence(text: str) -> str:
    sentences = re.split(r"(?<=[.!?])\s+", text)
    keywords = [
        "immunized", "vaccinated", "challenged", "in vitro", "assay", "ELISA",
        "flow cytometry", "parasitemia", "survival", "invasion", "serum", "splenocyte",
        "hepatocytes"
    ]
    for sentence in sentences:
        low = sentence.lower()
        if any(keyword in low for keyword in keywords):
            cleaned = re.sub(r"\s+", " ", sentence).strip()
            if cleaned:
                return cleaned
    return ""


def infer_direct_fields(entry: dict[str, str], title: str, abstract: str) -> dict[str, str]:
    text = "\n".join([title, abstract]).strip()
    lower_text = text.lower()
    row = dict(entry)

    if not row.get("Pathogen"):
        pathogen_patterns = [
            (r"plasmodium vivax", "Plasmodium vivax"),
            (r"plasmodium falciparum", "Plasmodium falciparum"),
            (r"plasmodium berghei", "Plasmodium berghei"),
            (r"plasmodium yoelii", "Plasmodium yoelii"),
            (r"plasmodium knowlesi", "Plasmodium knowlesi"),
            (r"plasmodium malariae", "Plasmodium malariae"),
            (r"plasmodium ovale", "Plasmodium ovale"),
            (r"plasmodium", "Plasmodium"),
            (r"malaria", "Plasmodium"),
        ]
        for pattern, value in pathogen_patterns:
            if re.search(pattern, lower_text, re.I):
                row["Pathogen"] = value
                break

    if not row.get("Vaccine Type"):
        if re.search(r"\b(mrna|rna)\b", lower_text):
            row["Vaccine Type"] = "RNA vaccine"
        elif re.search(r"\bdna\b", lower_text):
            row["Vaccine Type"] = "DNA vaccine"
        elif re.search(r"\bprotein\b|\bsubunit\b|\bchimeric\b", lower_text):
            row["Vaccine Type"] = "subunit vaccine"
        elif re.search(r"\bsporozoite\b|\bwhole organism\b", lower_text):
            row["Vaccine Type"] = "whole organism vaccine"

    if not row.get("Vaccine Formulation"):
        if re.search(r"lipid nanoparticle|lnp", lower_text):
            row["Vaccine Formulation"] = "lipid nanoparticle"
        elif re.search(r"liposome", lower_text):
            row["Vaccine Formulation"] = "liposome"
        elif re.search(r"virosome|iscomatrix|adjuvant", lower_text):
            row["Vaccine Formulation"] = "adjuvanted formulation"

    if not row.get("Adjuvant"):
        adjuvant_patterns = [
            r"\bAS01E\b|\bAS01\b|\bAS02A\b|\bAS03\b",
            r"\bMontanide\b|\bMontanide ISA-720\b|\bMontanide ISA 720\b",
            r"\bTitreMax Gold\b",
            r"\bCpG\b|\bMF59\b|\balum\b|\bAlum\b",
            r"\bβ-defensin\b|\bBeta-defensin\b|\bdefensin\b",
            r"\bFreund's adjuvant\b|\bFreund\b",
            r"\bMPLA\b|\bMPLA-SE\b",
            r"\bQS-21\b",
            r"\bSaponin\b",
        ]
        for pattern in adjuvant_patterns:
            match = re.search(pattern, text, re.I)
            if match:
                candidate = match.group(0).strip()
                if not is_generic_adjuvant_value(candidate):
                    row["Adjuvant"] = candidate
                    break

    if not row.get("Antigen"):
        antigen_candidates = [
            r"targeting the\s+([A-Za-z0-9][A-Za-z0-9./_\-]{1,80})\s+antigen",
            r"targeting\s+([A-Za-z0-9][A-Za-z0-9./_\-]{1,80})",
            r"encoding\s+([A-Za-z0-9][A-Za-z0-9./_\-]{1,80})",
            r"(?:vaccine|vaccines)\s+against\s+([A-Za-z0-9][A-Za-z0-9./_\-]{1,80})",
            r"(?:Pvs25|PvCSP|MSP119|E140|CSP|AMA1|MSP1|Pfs25|CSP-MSP119|PfCSP|TRAP|Rhoptry proteins|circumsporozoite protein)",
        ]
        for pattern in antigen_candidates:
            match = re.search(pattern, text, re.I)
            if match:
                candidate = match.group(1) if match.groups() else match.group(0)
                candidate = str(candidate).strip()
                if not is_generic_antigen_value(candidate) and candidate.lower() not in {"plasmodium", "malaria"}:
                    row["Antigen"] = candidate
                    break

    if not row.get("Gene or Protein Antigen") and row.get("Antigen"):
        row["Gene or Protein Antigen"] = row["Antigen"]

    if not row.get("Lab Model or Cell"):
        if re.search(r"\bBALB/c\b|\bBALB/c mice\b|BALB/c mouse", text, re.I):
            row["Lab Model or Cell"] = "BALB/c mouse"
        elif re.search(r"\bC57BL/6\b|C57BL/6J", text, re.I):
            row["Lab Model or Cell"] = "C57BL/6 mouse"
        elif re.search(r"\bRhesus macaques\b|Macaca mulatta|Macaca fascicularis|Aotus", text, re.I):
            row["Lab Model or Cell"] = "non-human primate"
        elif re.search(r"\bhepatocytes\b", text, re.I):
            row["Lab Model or Cell"] = "hepatocytes"
        elif re.search(r"\bmosquito\b|Anopheles", text, re.I):
            row["Lab Model or Cell"] = "mosquito vector"
        elif re.search(r"\bmice\b|\bmouse\b", text, re.I):
            row["Lab Model or Cell"] = "mouse"

    if not row.get("Target Vaccine Recipient or Host"):
        if re.search(r"BALB/c\s+mouse|balb/c\s+mouse", text, re.I):
            row["Target Vaccine Recipient or Host"] = "BALB/c mouse"
        elif re.search(r"\bAfrican infants\b|\binfants\b|\bchildren\b|\bHomo sapiens\b|\bhumans\b|\bhuman\b", text, re.I):
            row["Target Vaccine Recipient or Host"] = "Homo sapiens"
        elif re.search(r"mice|mouse", text, re.I):
            row["Target Vaccine Recipient or Host"] = "mice"
        elif re.search(r"humans|human", text, re.I):
            row["Target Vaccine Recipient or Host"] = "Homo sapiens"

    if not row.get("Experiment Used to Investigate the Vaccine"):
        experiment = extract_experiment_sentence(text)
        if experiment:
            row["Experiment Used to Investigate the Vaccine"] = experiment

    if not row.get("Vaccine Development Stage"):
        if re.search(r"phase\s*[1-3]|clinical trial|trial", lower_text):
            row["Vaccine Development Stage"] = "vaccine in clinical trial"
        elif re.search(r"licensed|approved|WHO|prequalified|authorized|emergency use", lower_text):
            row["Vaccine Development Stage"] = "licensed vaccine"
        else:
            row["Vaccine Development Stage"] = "vaccine in research"

    if not row.get("Vaccine Efficacy"):
        efficacy_patterns = [
            r"(complete|full|sterilizing|significant|robust|strong|high)\s+(protection|protection against|efficacy)",
            r"(protection|protected)\s+(against|from)\s+.*?\b(100%|90%|80%|significant|substantial|sterilizing|robust)\b",
            r"(reduced|decrease|lowered)\s+(parasitemia|infection|disease)\s+(by|of)\s+.*?\b(\d+%|significantly)\b",
            r"(survival|challenge)\s+(rate|outcome)\s+.*?\b(\d+%|100%|90%|80%)\b",
            r"(sterilizing|protection|immune protection)\s+(against|following)\s+.*?\b(challenge|infection)\b",
        ]
        for pattern in efficacy_patterns:
            match = re.search(pattern, text, re.I)
            if match:
                row["Vaccine Efficacy"] = match.group(0).strip()
                break

    if not row.get("Immune Response"):
        immune_patterns = [
            r"(IgG|antibody|antibodies|humoral response|T-cell|T cell|CD8\+|CD4\+|IFN-γ|IFN-gamma|IFN gamma|cellular immunity|sterilizing T cell-mediated immunity)",
            r"(elicited|induced|triggered)\s+(strong|robust|high|potent)\s+(IgG|antibody|antibodies|immune response)",
            r"(neutralizing|anti-.*?\s+antibody|antigen-specific)\s+(response|responses)",
            r"(antibody titers|antigen-specific antibodies|cell-mediated immunity|IFN-gamma production)",
        ]
        for pattern in immune_patterns:
            match = re.search(pattern, text, re.I)
            if match:
                row["Immune Response"] = match.group(0).strip()
                break

    return row


def normalize_entry(entry: dict[str, str], pmid: str, title: str, abstract: str = "", num: int | None = None) -> dict[str, str]:
    row: dict[str, str] = {"Num": str(num) if num is not None else "", "PMID": pmid, "Title": title, "Abstract": abstract}
    aliases = {
        "Extracted Vaccine Name": ["Extracted Vaccine Name", "Extracted vaccine name"],
        "Proposed Vaccine Name": ["Proposed Vaccine Name", "Proposed vaccine name"],
        "Combination Vaccine": ["Combination Vaccine", "Combination vaccine"],
        "Vaccine Type": ["Vaccine Type", "Vaccine type"],
        "Pathogen": ["Pathogen", "Pathogen(s)"],
        "Antigen": ["Antigen", "Antigen(s)"],
        "Vaccine Formulation": ["Vaccine Formulation", "Vaccine formulation"],
        "Adjuvant": ["Adjuvant", "Adjuvant(s)"],
        "Target Vaccine Recipient or Host": ["Target Vaccine Recipient or Host", "Target vaccine recipient or host"],
        "Lab Model or Cell": ["Lab Model or Cell", "Lab model or cell"],
        "Vaccine Development Stage": ["Vaccine Development Stage", "Vaccine development stage"],
        "Experiment Used to Investigate the Vaccine": ["Experiment Used to Investigate the Vaccine", "Experiment used to investigate the vaccine"],
        "Vaccine Efficacy": ["Vaccine Efficacy", "Vaccine efficacy"],
        "Immune Response": ["Immune Response", "Immune response"],
    }
    for canonical, names in aliases.items():
        value = ""
        for name in names:
            if name in entry:
                value = normalize_field_value(canonical, entry.get(name, ""))
                break
        if canonical == "Combination Vaccine" and not value:
            value = "no"
        row[canonical] = value

    proposed = row.get("Proposed Vaccine Name", "").strip()
    if not proposed:
        proposed = row.get("Extracted Vaccine Name", "").strip()
    row["Proposed Vaccine Name"] = normalize_field_value("Proposed Vaccine Name", proposed)

    row = infer_direct_fields(row, title, abstract)
    if is_generic_antigen_value(row.get("Antigen")):
        row["Antigen"] = ""
    has_core_evidence = bool(
        clean_text_fragment(row.get("Pathogen"))
        or clean_text_fragment(row.get("Vaccine Type"))
        or clean_text_fragment(row.get("Antigen"))
        or clean_text_fragment(row.get("Extracted Vaccine Name"))
    )
    if has_core_evidence:
        row["Proposed Vaccine Name"] = build_proposed_name(row)
    else:
        row["Proposed Vaccine Name"] = "Not reported"
    for field in FIELDS:
        if field in {"Num", "PMID", "Title", "Abstract"}:
            continue
        if field not in row or row.get(field, "") in {"", None}:
            row[field] = "Not reported"
    return row


def write_excel(rows: list[dict[str, str]], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "vaccine_extraction"
    ws.append(FIELDS)
    for row in rows:
        ws.append([row.get(field, "") for field in FIELDS])

    for cell in ws[1]:
        cell.font = Font(bold=True)
    ws.freeze_panes = "A2"
    for column_cells in ws.columns:
        max_length = 0
        for cell in column_cells:
            value = cell.value or ""
            try:
                max_length = max(max_length, len(str(value)))
            except Exception:
                pass
        ws.column_dimensions[column_cells[0].column_letter].width = min(max_length + 2, 40)
    wb.save(output_path)


def process_one(row: dict[str, str], prompt_text: str, model_name: str, idx: int, total: int) -> list[dict[str, str]]:
    pmid = str(row.get("PMID", "")).strip()
    title = str(row.get("Title", "")).strip()
    abstract = str(row.get("Abstract", "")).strip()
    if not pmid or not abstract:
        print(f"Skipping row {idx}: missing PMID or abstract.")
        return []

    user_text = build_user_message(row)
    print(f"Processing {idx}/{total}: PMID {pmid}")
    raw_response = call_llm(prompt_text, user_text, model_name)
    parsed_blocks = parse_block(raw_response)
    if not parsed_blocks:
        print(f"No structured block parsed for PMID {pmid}; raw response saved to stderr.", file=sys.stderr)
        print(raw_response[:1000], file=sys.stderr)
        return []

    results: list[dict[str, str]] = []
    for order_index, block in enumerate(parsed_blocks, start=1):
        result = normalize_entry(block, pmid, title, abstract, num=order_index)
        results.append(result)
    return dedupe_rows(results)


def main() -> None:
    args = parse_args()
    try:
        load_env()
        model_name = args.model or os.environ.get("MODEL", "gpt-4o-mini")
        prompt_text = extract_prompt_text(args.prompt)
        rows = read_rows(args.input, limit=args.limit)
        if not rows:
            raise ValueError(f"No rows found in input CSV: {args.input}")

        extracted_rows: list[dict[str, str]] = []
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as executor:
            futures = [
                executor.submit(process_one, row, prompt_text, model_name, idx, len(rows))
                for idx, row in enumerate(rows, start=1)
            ]
            for future in futures:
                extracted_rows.extend(future.result())

        filtered_rows: list[dict[str, str]] = []
        for row in extracted_rows:
            if is_meaningful_vaccine_row(row, row.get("Title", ""), ""):
                filtered_rows.append(row)

        filtered_rows = dedupe_rows(filtered_rows)

        for idx, row in enumerate(filtered_rows, start=1):
            row["Num"] = str(idx)

        write_excel(filtered_rows, args.output)
        print(f"Processed {len(rows)} abstracts; extracted {len(extracted_rows)} vaccine records.")
        print(f"Output Excel: {args.output}")
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
