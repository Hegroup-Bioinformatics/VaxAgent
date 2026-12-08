# Vaccine Data Curator: Klebsiella pneumoniae

## Task

Retrieve PubMed literature for vaccine studies involving *Klebsiella pneumoniae* using the search keywords:

```text
klebsiella pneumoniae vaccine
```

The pathogen for this workflow is **Klebsiella pneumoniae**.

## Initial Search

The initial PubMed ESearch count reported **880 records**.

## Download Issue

The original Step 1 workflow encountered HTTP 429 "Too Many Requests" responses from the PubMed E-utilities service. This occurred because the script did not retry rate-limited requests.

## Script Fix

The script was updated to:

- Use a shared HTTP session.
- Set a descriptive `User-Agent` header.
- Retry HTTP 429 rate-limit responses.
- Honor `Retry-After` when supplied by PubMed.
- Retry transient HTTP 5xx responses.
- Add paced delays between PubMed requests.

The retry-aware copy was saved as:

```text
scripts/step1_search_pmid_abstract_non_review_with_retry.py
```

The script also retains the original workflow behavior: PubMed records are filtered for abstracts and recent reviews are saved separately.

## Download Results

The retry-aware Step 1 workflow was run successfully with:

```bash
./.venv/bin/python scripts/step1_search_pmid_abstract_non_review.py --query "klebsiella pneumoniae vaccine" --out-dir outputs_Klebsiella_pneumoniae --log-dir logs_Klebsiella_pneumoniae --retmax 50 --limit 20 --review-limit 50
```

The results were:

- Total PubMed matches: 880
- PubMed IDs retrieved: 716
- Abstract-available non-review records saved: 20
- Recent review records saved: 50
- Review articles excluded from the main non-review CSV: 105
- Records without abstracts excluded: 30

## Output Locations

The Step 1 outputs were saved under:

- `outputs_Klebsiella_pneumoniae/`
  - `Step1_search_pmid_abstract_non_review.csv`
  - `Step1_search_pmid_recent_review_10y.csv`
  - `Step1_search_pmid_abstract_non_review_summary.txt`
- `logs_Klebsiella_pneumoniae/`
  - `step1_search_pmid_abstract_non_review.log`
- `inputs_Klebsiella_pneumoniae/`

## Validation

The retry-aware script was compiled successfully with:

```bash
./.venv/bin/python -m py_compile scripts/step1_search_pmid_abstract_non_review_with_retry.py
```

The separate script copy is ready for use in future PubMed searches where temporary rate limiting is possible.
