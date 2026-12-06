# Vaccine Data Curator Agent

## Description
Query vaccine literature using keywords from PubMed, download abstracts of interest, extract structured vaccine evidence, review candidate records, identify novel vaccines, and output CSV files aligned with VIOLIN loading tables and VO vaccine template.

## Operating Instructions

### Step 1: Literature Retrieval

**Purpose**: Search PubMed using a pathogen-only, disease-only, or combined `Pathogen vaccine OR Disease vaccine` query and save PubMed records for downstream review and extraction. This step supports two script choices, depending on whether the user wants to retrieve papers with abstracts only or keep the full main workflow output.

**Available scripts**:
1. `scripts/step1_search_pmid_abstract_non_review.py`
   - Main workflow script.
   - Searches PubMed, excludes review articles from the main non-review output, excludes records without abstracts, and separately saves recent review papers published within the last 10 years.
   - Recommended when the user wants both the main filtered publication CSV and the recent review CSV.

2. `scripts/step1_search_pmid_abstract_non_review_with_abstract_only.py`
   - Abstract-only variant.
   - Downloads records only when an abstract is available and applies the same review/non-review filtering logic.
   - Recommended when the user specifically wants to download paper records only if abstracts are available.

**Command format**:
```bash
python scripts/step1_search_pmid_abstract_non_review.py --query "QUERY_TEXT" --out-dir outputs_<pathogen_or_disease> --log-dir logs_<pathogen_or_disease> --retmax 50 --limit 20 --review-limit 50
```

```bash
python scripts/step1_search_pmid_abstract_non_review_with_abstract_only.py --query "QUERY_TEXT" --out-dir outputs_<pathogen_or_disease> --log-dir logs_<pathogen_or_disease> --retmax 50 --limit 20 --review-limit 50
```

**Example commands**:
```bash
python scripts/step1_search_pmid_abstract_non_review.py --query "Malaria vaccine" --out-dir outputs_Malaria --log-dir logs_Malaria --retmax 50 --limit 20 --review-limit 50
python scripts/step1_search_pmid_abstract_non_review_with_abstract_only.py --query "Malaria vaccine" --out-dir outputs_Malaria --log-dir logs_Malaria --retmax 50 --limit 20 --review-limit 50
python scripts/step1_search_pmid_abstract_non_review.py --query "Brucella vaccine OR Brucellosis vaccine" --out-dir outputs_Brucella --log-dir logs_Brucella --retmax 50 --limit 20 --review-limit 50
```

**Input**: Keywords for the search query in the format `Pathogen vaccine`, `Disease vaccine`, or `Pathogen vaccine OR Disease vaccine`. For example:
- Brucella-only: `Brucella vaccine`
- Disease-only: `Brucellosis vaccine`
- Combined: `Brucella vaccine OR Brucellosis vaccine`
- Malaria example: `Malaria vaccine`

**Expected outputs**:
- Main non-review CSV: `outputs_<pathogen_or_disease>/Step1_search_pmid_abstract_non_review.csv`
  - Contains abstract-available, non-review PubMed records.
  - Includes: PubMed ID, title, authors, journal, publication date, and abstract text.
- Abstract-only variant CSV: `outputs_<pathogen_or_disease>/Step1_search_pmid_abstract_available_only.csv`
  - Produced by `scripts/step1_search_pmid_abstract_non_review_with_abstract_only.py`.
  - Contains only records with available abstracts.
  - Includes: PubMed ID, title, authors, journal, publication date, and abstract text.
- Recent review CSV: `outputs_<pathogen_or_disease>/Step1_search_pmid_recent_review_10y.csv`
  - Contains review papers only.
  - Includes: PubMed ID, title, authors, journal, and publication date.
  - Restricted to records published within the last 10 years.
- Summary file: `outputs_<pathogen_or_disease>/Step1_search_pmid_abstract_non_review_summary.txt` (or the analogous abstract-only summary file)
  - Reports search date, query, total PubMed matches, returned IDs, counts of excluded reviews, excluded missing-abstract papers, saved non-review records, and saved recent review records.
- Log file: `logs_<pathogen_or_disease>/step1_search_pmid_abstract_non_review.log` or `logs_<pathogen_or_disease>/step1_search_pmid_abstract_only.log`
  - Stores runtime messages, warnings, and any errors.

**Filtering logic**:
1. Search PubMed and report the total result count before downloading anything.
2. Download the returned IDs for the current query.
3. Exclude review articles from the main non-review output.
4. Exclude papers without an abstract from the main non-review output.
5. Save the final filtered non-review papers to the main CSV.
6. Separately identify review papers and retain only those published within the last 10 years in the review CSV.
7. Save all CSV outputs as UTF-8 with BOM so special characters are preserved and Excel can read them correctly.
8. Keep the output and log folders aligned with the pathogen or disease name, for example `outputs_Malaria` and `logs_Malaria`.

**Note**:
1. Please provide the total number of PubMed matches before download so the search scope is transparent and reproducible.
2. Ensure that the output and log folders exist before running the script to avoid errors during file saving.
3. This logic should be used for all future searches, including pathogen-only, disease-only, and combined pathogen OR disease queries.
4. The user may choose either script at this step depending on whether they want the general workflow output or the abstract-only download mode.
5. Important PubMed limitation: ESearch is capped at 9,999 IDs per request, and `retstart` cannot exceed 9998. Any request beyond that limit must be clamped by the script or narrowed by query filtering. If a query has more than 9,999 matches, the script will only retrieve the first valid PubMed batch and will report this in the console/log output.

### Step 2: LLM-Based Classification, Metadata Extraction, and Entity Normalization 

**Purpose**: Using UMICH GPT Toolkit API to perform LLM-based classification of papers and extract structured vaccine evidence. This step ensures that only relevant papers are considered and that the extracted data is organized and normalized for further analysis.

Step-by-step setup (first time only)

1. Obtain a UMICH GPT Toolkit API key
Go to https://toolkit.umgpt.umich.edu, sign in with your UMICH credentials, and generate an API key.

2. Create / update .env in the project root
OPENAI_API_KEY=<paste-your-key-here>
OPENAI_API_BASE=https://api.toolkit.umgpt.umich.edu/v1
MODEL=gpt-4o-mini
The .env file is listed in .gitignore — it will never be committed to version control.

3. Install Python dependencies
.venv/bin/pip install openai python-dotenv

Task 1: Validate whether a paper studies a vaccine of interest.

**LLM Model**: UMICH GPT Toolkit API (gemini-3.8-flash)

**Input file**: The final Step 1 non-review abstract dataset, for example:
- `outputs_Malaria/Step1_search_pmid_abstract_non_review.csv`

This file is the direct input to Step 2. It contains the downloaded PubMed records with available abstracts and publication metadata. The classification script uses the `PMID`, `Title`, and `Abstract` fields, while `Pathogen` and `Disease` values are passed through the prompt context to improve classification accuracy.

**Reusable prompt**:
- `prompts/Step2.1_vaccine-classification_prompt.txt`

A reusable template that instructs the model to decide whether each abstract is about a vaccine of interest for the specific pathogen/disease and to output a decision and reason.

**Reusable scripts**:
1. `scripts/step2_1_classify_malaria_vaccine_papers.py`
   - Reads the Step 1 CSV and classifies each abstract with the UMICH GPT Toolkit API.
   - Writes the full decision table to `outputs_Malaria/Step2.1_vaccine_classification.csv`.
   - Uses a parallel worker pool (`--workers`) to process large abstract batches.
2. `scripts/filter_csv_rows_by_value.py`
   - Keeps only rows where the decision column equals `Yes`.
   - Produces the yes-only subset from the Step 2 classification output.
3. `scripts/step2_1_filter_yes_and_join_step1_metadata.py`
   - Filters the Step 2 CSV to `Yes` rows.
   - Joins the PMID back to the Step 1 metadata file.
   - Keeps `PMID`, `Title`, `Reason`, `Abstract`, and `PublicationDate`.
   - Sorts the final file by `PublicationDate` descending so the newest paper appears first.

**Reusable command examples**:
```bash
# Step 2 classification from Step 1 abstract CSV to full classification CSV
.venv/bin/python scripts/step2_1_classify_malaria_vaccine_papers.py \
  --input outputs_Malaria/Step1_search_pmid_abstract_non_review.csv \
  --output outputs_Malaria/Step2.1_vaccine_classification.csv \
  --pathogen Plasmodium \
  --disease Malaria \
  --workers 6

# Keep only the papers classified as Yes
python scripts/filter_csv_rows_by_value.py \
  --input outputs_Malaria/Step2.1_vaccine_classification.csv \
  --output outputs_Malaria/Step2.1_vaccine_classification_yes.csv \
  --column "Malaria vaccine decision" \
  --value Yes

# Join the Yes rows with Step 1 metadata and write the final newest-first UTF-8 CSV
python scripts/step2_1_filter_yes_and_join_step1_metadata.py \
  --step2 outputs_Malaria/Step2.1_vaccine_classification.csv \
  --step1 outputs_Malaria/Step1_search_pmid_abstract_non_review.csv \
  --output outputs_Malaria/step2.1_vaccine_classification_yes_with_abstract_and_date_sorted_utf8.csv
```

**Output files**:
- Full Step 2 classification output: `outputs_Malaria/Step2.1_vaccine_classification.csv`
- Yes-only subset: `outputs_Malaria/Step2.1_vaccine_classification_yes.csv`
- Final enriched file with abstract + publication date: `outputs_Malaria/step2.1_vaccine_classification_yes_with_abstract_and_date_sorted_utf8.csv`

The final output file is UTF-8 encoded and sorted by `PublicationDate` from newest to oldest, with columns:
- `PMID`
- `Title`
- `Reason`
- `Abstract`
- `PublicationDate`

This is the workflow that converts the Step 1 PubMed abstract CSV into the final Step 2 decision CSV and then into the sorted, metadata-enriched Yes-only paper list for downstream review or extraction.

Task 2: Extract structured vaccine evidence from the validated abstracts and save the results in CSV UTF-8 format.

**Reusable prompt**:
- `prompts/Step2.2_vaccine-extraction_prompt.txt`
  A prompt template that can be used to guide the extraction of structured vaccine evidence from the validated abstracts, including any specific instructions for the extraction task and output expectations and format requirements.

**Script used**:
- `scripts/step2_2_extract_vaccine_data.py`

**Actual command used in this project**:
```bash
# remaining chunk processing for the final extraction batches
for i in 19 20 21 22 23; do
  f=$(printf 'batch_%03d' "$i")
  ./.venv/bin/python scripts/step2_2_extract_vaccine_data.py \
    --input "outputs_Malaria/step2.2_chunks/${f}.csv" \
    --output "outputs_Malaria/step2.2_chunks/${f}.xlsx" \
    --limit 100 \
    --workers 6
 done
```

**Input files**:
- `outputs_Malaria/step2.1_vaccine_classification_yes_with_abstract_and_date_sorted_utf8.csv`
- Chunked candidate inputs under `outputs_Malaria/step2.2_chunks/`, including `batch_001.csv` through `batch_023.csv`

**Output files**:
- Per-batch Excel workbooks: `outputs_Malaria/step2.2_chunks/batch_001.xlsx` through `outputs_Malaria/step2.2_chunks/batch_023.xlsx`
- Final merged workbook: `outputs_Malaria/step2.2_vaccine_extraction_all.xlsx`
- Row counts were checked for each workbook, and the combined workbook was assembled by appending all completed chunk files in order before renumbering the `Num` column.

This Step 2 Task 2 workflow processed the validated malaria-vaccine abstract list, extracted structured vaccine evidence in rows, and saved the results as per-chunk Excel files before assembling the final consolidated extraction workbook.


Task 3: Validate any vaccines or vaccine candidates available in the VO or VIOLIN datasets.

**Input file preparation**: The input files for this task should be extracted from VO and VIOLIN vaccine tables before running the evidence-extraction LLM.

The pathogen and disease of interest should be specified when extracting rows from the VO and VIOLIN vaccine files.

**Reusable scripts**:
- `scripts/extract_vo_vaccine_rows.py`
  - Reads `vo/vaccine.csv`.
  - Keeps rows where `immunizes against pathogen` contains the target pathogen and `immunizes against disease` contains the target disease.
  - Saves the filtered rows as CSV UTF-8 with the original header intact.
- `scripts/extract_violin_vaccine_rows.py`
  - Reads `violin-data/t_vaccine_enriched.csv`.
  - Keeps rows where `resolved_pathogen_name` contains the target pathogen.
  - Saves the filtered rows as CSV UTF-8 with the original header intact.

**Example commands**:
```bash
# Extract VO rows matching Plasmodium + Malaria
python scripts/extract_vo_vaccine_rows.py \
  --input vo/vaccine.csv \
  --pathogen Plasmodium \
  --disease Malaria \
  --output-dir inputs_Malaria

# Extract VIOLIN rows matching Plasmodium
python scripts/extract_violin_vaccine_rows.py \
  --input violin-data/t_vaccine_enriched.csv \
  --pathogen Plasmodium \
  --output-dir inputs_Malaria
```

**Expected output files**:
- `inputs_Malaria/vo_vaccines_plasmodium_malaria.csv`
- `inputs_Malaria/violin_vaccines_plasmodium.csv`

These extracted files should keep the original header row and include only rows that match the specified pathogen and disease criteria. The output format must be CSV UTF-8, and the files should live under the pathogen-specific inputs folder such as `inputs_Malaria`.

**Note**: Ensure that the input file from Step 1 exists and is correctly formatted before running this script.





