name: Update HSI Research Data

on:
  workflow_dispatch:
  schedule:
    # Mon-Fri 17:15 HKT (09:15 UTC) & 18:30 HKT (10:30 UTC)
    - cron: "15 9 * * 1-5"
    - cron: "30 10 * * 1-5"

permissions:
  contents: write

jobs:
  fetch-and-commit:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Setup Python
        uses: actions/setup-python@v5
        with:
          python-version: "3.11"

      - name: Install dependencies
        run: |
          python -m pip install --upgrade pip
          pip install yfinance pandas

      - name: Fetch latest HSI data and merge HKEX OI
        run: python scripts/fetch_hsi_data.py

      - name: Commit updated data
        run: |
          git config user.name "github-actions[bot]"
          git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
          git add data/hsi_1d.csv data/manifest.json
          if git diff --staged --quiet; then
            echo "No data changes to commit."
          else
            git commit -m "chore(data): auto-update HSI daily bars [skip ci]"
            git push
          fi
