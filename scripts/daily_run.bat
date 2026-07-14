@echo off
cd /d "%~dp0\.."
call .venv\Scripts\activate.bat
python scripts\backfill_historical.py
python scripts\compute_kpis.py
python scripts\log_predictions.py
python scripts\evaluate_predictions.py
python scripts\sync_supabase.py
