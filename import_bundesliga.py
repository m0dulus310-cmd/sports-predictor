import subprocess
import sys

for s in ['2324', '2223', '2122']:
    print(f"\n=== Importing D1_{s}.csv ===")
    result = subprocess.run(
        [sys.executable, 'src/sports/football/importers/csv_importer.py', f'data/csv/D1_{s}.csv', '--league', 'Bundesliga'],
        capture_output=True, text=True
    )
    print(result.stdout)
    if result.stderr:
        print("STDERR:", result.stderr)
    if result.returncode != 0:
        print(f"FAILED with exit code {result.returncode}")
