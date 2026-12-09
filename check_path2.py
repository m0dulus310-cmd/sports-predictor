import os
file_path = os.path.abspath('src/sports/football/stats/validate_stats.py')
# Go up 4: stats -> football -> sports -> src
src_path = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(file_path))))
print(f'src path: {src_path}')
print(f'core exists: {os.path.exists(os.path.join(src_path, "core"))}')
print(f'db exists: {os.path.exists(os.path.join(src_path, "db"))}')