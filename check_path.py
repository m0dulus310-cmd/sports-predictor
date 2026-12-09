import os
file_path = os.path.abspath('src/sports/football/stats/validate_stats.py')
print(f'File: {file_path}')
path = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(file_path)))))
print(f'Project root: {path}')
print(f'Core exists: {os.path.exists(os.path.join(path, "core"))}')