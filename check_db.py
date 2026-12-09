import os
file_path = os.path.abspath('src/download_data.py')
print(f'Download file: {file_path}')
db_path = os.path.join(os.path.dirname(os.path.dirname(file_path)), 'data', 'matches.db')
print(f'Download DB path: {db_path}')
print(f'Exists: {os.path.exists(db_path)}')
print(f'Project root data: {os.path.exists("data/matches.db")}')
print(f'src/data: {os.path.exists("src/data/matches.db")}')