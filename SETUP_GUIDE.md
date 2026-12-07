# MSME Cash-Flow Underwriting — Setup & Infrastructure Guide

Complete Windows PowerShell command log from repository initialization through 4-Dataset Hybrid Bronze Parquet creation, AWS S3 Medallion infrastructure provisioning (`ap-southeast-2`), and Bronze S3 data upload.

---

## 1. Initialize Git & Connect to GitHub
```powershell
# Initialize local Git repo and configure user identity
git init
git config --global user.name "Your Name"
git config --global user.email "your-email@example.com"

# Stage and commit .gitignore first (excludes heavy data/ files from GitHub)
git add .gitignore
git commit -m "Add gitignore"
git branch -M main

# Link local repo to GitHub and sync initial README.md
git remote add origin https://github.com<your-username>/msme-cashflow-underwriting.git
git pull origin main --allow-unrelated-histories --no-edit
git push -u origin main
```

---

## 2. Create Project Folder Structure & Install Python Libraries
```powershell
# Create raw (4 sources), bronze, scripts, and infrastructure directories
New-Item -ItemType Directory -Force -Path data\raw\sba, data\raw\bank_ledger, data\raw\fred, data\raw\dataco, data\bronze\sme_hybrid, scripts, infra\terraform | Out-Null

# Install core data engineering & AWS SDK libraries
pip install polars pyarrow requests huggingface_hub boto3 awscli
```

---

## 3. Acquire Free Open-Licensed Raw Datasets & Audit Raw Counts
```powershell
# 1. Download synthetic commercial bank statements (Apache 2.0) via Hugging Face
python -c "from huggingface_hub import snapshot_download; snapshot_download(repo_id='AgamiAI/Indian-Bank-Statements', repo_type='dataset', local_dir='data/raw/bank_ledger')"

# 2. Download macroeconomic interest rate & commercial credit series (Public Domain)
python scripts\download_fred.py

# 3. U.S. SBA 7(a) FOIA Loan Dataset (Public Domain):
# Downloaded manually from data.sba.gov and placed at:
# data\raw\sba\FOIA_7a_FY2020_Present_asof_260930.csv

# 4. DataCo Smart Supply Chain B2B Invoices (CC BY 4.0):
# Downloaded manually from Mendeley Data (DOI: 10.17632/8gx2fvg2k6.5) and placed at:
# data\raw\dataco\DataCoSupplyChainDataset.csv

# 5. Audit raw file sizes (in bytes and MB)
Get-ChildItem -Recurse data\raw -File | Select-Object Name, Length, @{Name="SizeMB";Expression={[math]::Round($_.Length / 1MB, 2)}}

# 6. Audit raw JSON bank statement file count
python -c "import glob; print('Raw bank ledger JSON files:', len(glob.glob('data/raw/bank_ledger/**/*.json', recursive=True)))"

# 7. Audit exact data row counts across all raw CSV files (handles headers, multiline fields & Latin-1 encoding)
python -c "import polars as pl, glob; [print(f, pl.scan_csv(f, encoding='utf8-lossy', ignore_errors=True).select(pl.len()).collect().item()) for f in glob.glob('data/raw/**/*.csv', recursive=True)]"

```

---

## 4. Inspect Raw Schemas, Build Bronze Tables & Audit Bronze Counts
```powershell
# 1. Inspect JSON bank statement keys, SBA CSV columns, DataCo schema, and macro series
python scripts\inspect_raw.py

# 2. Build standardized 4-dataset Bronze layer tables (with pre-application temporal leakage filter):
# - data/bronze/sme_hybrid/dim_sme_applications.parquet
# - data/bronze/sme_hybrid/fact_bank_ledger.parquet
# - data/bronze/sme_hybrid/fact_b2b_invoices.parquet
# - data/bronze/sme_hybrid/fact_macro_priors.parquet
python scripts\build_hybrid_dataset.py

# 3. Run built-in Bronze validation (row counts, null counts, and sample records)
python scripts\verify_bronze.py

# 4. Audit exact row counts and column schemas across all Bronze Parquet files (metadata-only, zero RAM)
python -c "import polars as pl, glob; [print(f, pl.scan_parquet(f).select(pl.len()).collect().item()) for f in sorted(glob.glob('data/bronze/sme_hybrid/*.parquet'))]"

```

---

## 5. Save & Push Phase 0 Bronze Checkpoint to GitHub
```powershell
git status
git add .gitignore README.md SETUP_GUIDE.md scripts/
git commit -m "feat(bronze): complete 4-dataset hybrid ingestion with DataCo B2B invoices"
git push
```

---

## 6. Phase 1: Provision AWS S3 Medallion Buckets via Terraform
> **Note on Region (`ap-southeast-2`):** The AWS Organization SCP (`p-hxegi4m2`) restricts resource creation to Asia Pacific (Sydney) `ap-southeast-2`. Ensure `default = "ap-southeast-2"` is set in `infra/terraform/main.tf` (or `variables.tf`).

```powershell
# 1. Extract Terraform Windows AMD64 binary to C:\terraform and register in PATH (idempotent)
New-Item -ItemType Directory -Force -Path C:\terraform | Out-Null
Expand-Archive -Path "\$env:USERPROFILE\Downloads\terraform_*_windows_amd64.zip" -DestinationPath C:\terraform -Force
\$currentPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (\$currentPath -notlike "*C:\terraform*") {
    [Environment]::SetEnvironmentVariable("Path", "\$currentPath;C:\terraform", "User")
}
\$env:Path += ";C:\terraform"
terraform --version

# 2. Configure AWS IAM programmatic credentials (Sydney region: ap-southeast-2)
aws configure
# • AWS Access Key ID: (paste your Access Key)
# • AWS Secret Access Key: (paste your Secret Key)
# • Default region name: ap-southeast-2
# • Default output format: json
aws sts get-caller-identity

# 3. Initialize, preview, and apply Terraform Infrastructure-as-Code
# Creates:
# - msme-cashflow-underwriting-bronze-5bd6f33d
# - msme-cashflow-underwriting-silver-5bd6f33d
# - msme-cashflow-underwriting-gold-5bd6f33d
# - msme-cashflow-underwriting-ml-registry-5bd6f33d
Push-Location infra\terraform
terraform init
terraform plan -out=tfplan
terraform apply tfplan
Remove-Item tfplan
Pop-Location
```

---

## 7. Upload Bronze Parquet Tables to AWS S3
```powershell
# 1. Make sure AWS CLI default region is set to Sydney (ap-southeast-2)
aws configure set region ap-southeast-2

# 2. Upload your 4 Bronze Parquet files to the S3 Bronze bucket
aws s3 cp data\bronze\sme_hybrid\ s3://msme-cashflow-underwriting-bronze-5bd6f33d/sme_hybrid/ --recursive

# 3. Verify all 4 files appear in S3
aws s3 ls s3://msme-cashflow-underwriting-bronze-5bd6f33d/sme_hybrid/
aws s3 ls s3://msme-cashflow-underwriting-bronze-5bd6f33d/sme_hybrid/ --human-readable
```

---

## 8. Save & Push Phase 1 Infrastructure Checkpoint to GitHub
```powershell
# 1.Ensure .terraform/, *.tfstate*, and plan files are ignored in .gitignore before staging
Add-Content -Path .gitignore -Value "`n**/.terraform/*`n*.tfstate`n*.tfstate.*`n*.tfvars`n*tfplan*`n"

# 2.Deduplicate .gitignore rules
Get-Content .gitignore | Select-Object -Unique | Set-Content .gitignore

# 3.Check staged files (ensure no data/ or .tfstate files appear)
git status

# 4. Commit and push Phase 1 checkpoint to GitHub
# Stage all modified and untracked files (respecting .gitignore)
git add .
git commit -m "feat(bronze-infra): set region to ap-southeast-2, populate bronze tables, and upload to S3"
git push
```
---

---

## 9. Expand Bronze Datasets (Historical SBA + Daily FRED) & Write Directly to S3
```powershell
# 1. Fetch daily FRED macro series (~26k rows across FEDFUNDS, DGS10, TBILL3M, DRBLACBS)
python scripts/download_fred.py

# 2. Rebuild Bronze Parquet tables locally and verify row counts & zero-null integrity
Remove-Item Env:S3_BRONZE_PATH -ErrorAction SilentlyContinue
python scripts/build_hybrid_dataset.py
python scripts/verify_bronze.py

# 3. Write updated Bronze Parquet tables directly to AWS S3 via s3fs
\$env:S3_BRONZE_PATH="s3://msme-cashflow-underwriting-bronze-5bd6f33d/sme_hybrid"
python scripts/build_hybrid_dataset.py
Remove-Item Env:S3_BRONZE_PATH -ErrorAction SilentlyContinue

# 4. Verify updated file sizes and timestamps in S3
aws s3 ls s3://msme-cashflow-underwriting-bronze-5bd6f33d/sme_hybrid/ --human-readable --summarize

# 5. Check staged files (ensure no data/ or .tfstate files appear)
git status

# 6. Stage updated scripts and setup guide, then commit and push checkpoint
git add .
git commit -m "feat(bronze): scale SBA historical loans, add daily FRED macro series, and stream directly to S3"
git push
```
## 10. Build Silver Layer (Point-in-Time Cleaning & Direct S3 Upload)

```powershell
# 1. Install AWS SDK for Python (if not already installed)
pip install boto3

# 2. Run Silver transformation script (cleans Bronze tables, performs as-of macro join, and uploads to S3)
python scripts/build_silver.py

# 3. Verify Silver Parquet files and total size in AWS S3
aws s3 ls s3://msme-cashflow-underwriting-silver-5bd6f33d/ --human-readable --summarize

# 4. Verify exact row and column shapes of Silver tables
python -c "import polars as pl; [print(f, pl.read_parquet(f'data/silver/sme_hybrid/{f}').shape) for f in ['silver_sme_applications.parquet', 'silver_bank_ledger.parquet', 'silver_b2b_invoices.parquet', 'silver_macro_priors.parquet']]"

# 5. Check staged files (ensure no data/ or .tfstate files appear)
git status

# 6. Stage updated scripts and setup guide, then commit and push checkpoint
git add .
git commit -m "feat(silver): build point-in-time silver layer and upload directly to S3"
git push
```
## 11. Build Gold Layer (Leakage-Free Feature Store & Direct S3 Upload)
```powershell
# 1. Run Gold feature engineering script (aggregates pre-application ledger cash-flows, B2B invoices & macro ratios)
python scripts/build_gold.py

# 2. Verify Gold Parquet file (515,077 rows x 36 features) and class distribution
aws s3 ls s3://msme-cashflow-underwriting-gold-5bd6f33d/ --human-readable --summarize
python -c "import polars as pl; df = pl.read_parquet('data/gold/sme_hybrid/gold_underwriting_features.parquet'); print('Gold Shape:', df.shape); print(df['default_flag'].value_counts().sort('default_flag'))"
```

---

## 12. Phase 2: Train XGBoost Model & Register to AWS S3 ML Registry
```powershell
# 1. Install ML training & evaluation dependencies
python -m pip install xgboost scikit-learn joblib scipy

# 2. Train XGBoost with StratifiedGroupKFold (grouped by bank_account_id), evaluate ROC-AUC/PR-AUC/KS,
#    and upload versioned model bundle + JSON run manifest to s3://msme-cashflow-underwriting-ml-registry-5bd6f33d/
python scripts/train_model.py

# 3. Verify registered model bundle and experiment run logs in AWS S3
aws s3 ls s3://msme-cashflow-underwriting-ml-registry-5bd6f33d/models/underwriting_xgb/latest/ --human-readable
aws s3 ls s3://msme-cashflow-underwriting-ml-registry-5bd6f33d/experiments/underwriting_xgb/ --human-readable

# 4. Ensure local model binaries are ignored, then commit and push Gold + Training checkpoint to GitHub
Add-Content -Path .gitignore -Value "`nartifacts/`nmlruns/`n"
Get-Content .gitignore | Select-Object -Unique | Set-Content .gitignore
git status
git add .
git commit -m "feat(gold-ml): build 515k-row gold feature store, train xgboost model, and register bundle in S3"
git push
```

---

## 13. Phase 3 (Upcoming): Real-Time FastAPI Scoring Service (`app/main.py`)
```powershell
# 1. Create root-level app/, tests/, and GitHub Actions workflow directories (separate from scripts/)
New-Item -ItemType Directory -Force -Path app, tests, .github\workflows | Out-Null

# 2. Install FastAPI serving & testing libraries
python -m pip install fastapi uvicorn pydantic httpx pytest

# 3. Run the FastAPI underwriting microservice locally (loads model from artifacts/ or S3 ml-registry)
python -m uvicorn app.main:app --reload --port 8000

# 4. Verify interactive Swagger docs & health endpoint in browser or PowerShell
# Browser: http://127.0.0
Invoke-RestMethod -Uri "http://127.0.0" -Method Get
```

---

## 14. Phase 4 (Upcoming): Containerize Underwriting API with Docker
```powershell
# 1. Build production Docker image for the FastAPI underwriting service
docker build -t msme-underwriting-api:v1.0.0 .

# 2. Run container locally (passing AWS credentials so container can pull latest model from S3)
docker run -d -p 8000:8000 `
  -e AWS_ACCESS_KEY_ID=$env:AWS_ACCESS_KEY_ID `
  -e AWS_SECRET_ACCESS_KEY=\$env:AWS_SECRET_ACCESS_KEY `
  -e AWS_DEFAULT_REGION=ap-southeast-2 `
  --name msme-api msme-underwriting-api:v1.0.0

# 3. Test containerized endpoint & stop container when done
Invoke-RestMethod -Uri "http://127.0.0" -Method Get
docker stop msme-api && docker rm msme-api
```

---

## 15. Phase 5 (Upcoming): Automated CI/CD Pipeline (`.github/workflows/ci.yml`)
```powershell
# 1. Run automated unit tests locally before pushing
python -m pytest tests/ -v

# 2. Validate Terraform formatting & configuration
Push-Location infra\terraform
terraform fmt -check
terraform validate
Pop-Location

# 3. Commit and push final MLOps serving + Docker + CI/CD checkpoint to GitHub
git status
git add .
git commit -m "feat(mlops): add FastAPI underwriting endpoint, Dockerfile, pytest suite, and GitHub Actions CI"
git push
```
