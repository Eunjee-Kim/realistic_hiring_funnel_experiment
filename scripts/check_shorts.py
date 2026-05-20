import csv
import sys
from pathlib import Path
p=Path('candidate_pool_annotated.csv')
if not p.exists():
    print('MISSING candidate_pool_annotated.csv')
    sys.exit(2)
count=0
with p.open(encoding='utf-8', newline='') as fh:
    r=csv.DictReader(fh)
    for i,row in enumerate(r):
        sid=(row.get('shorts_video_id') or '').strip()
        if sid:
            print(i, row.get('channel_id'), sid)
            count+=1
print('found',count)
