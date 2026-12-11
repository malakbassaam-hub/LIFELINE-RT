Set-Location (Split-Path $PSScriptRoot)
python -m unittest discover -s tests -v
python -m lifeline.bench --trials 200 --seed 2026
# optional UI test: pip install playwright ; playwright install chromium ; python tests/ui_check.py
