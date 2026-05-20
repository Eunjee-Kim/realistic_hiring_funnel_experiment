import csv
from pathlib import Path

# Load creator IDs from template
exec(open(Path('influencer_hiring_funnel/influencer_funnel/templates/influencer_funnel/creator_pool.py'), encoding='utf-8').read())
creator_ids = {c['id'] for c in CREATORS}
print(f"Creator pool: {len(creator_ids)} unique ids")
print("Sample creator ids:", list(creator_ids)[:3])

# Load CSV channel_ids
csv_path = Path('candidate_pool_annotated.csv')
csv_channel_ids = []
with csv_path.open(encoding='utf-8', newline='') as fh:
    r = csv.DictReader(fh)
    for row in r:
        cid = row.get('channel_id', '').strip()
        if cid:
            csv_channel_ids.append(cid)
print(f"\nCSV: {len(csv_channel_ids)} channel_ids")
print("Sample CSV channel_ids:", csv_channel_ids[:3])

# Find mismatches
mismatches = [c for c in csv_channel_ids if c not in creator_ids]
matches = [c for c in csv_channel_ids if c in creator_ids]
print(f"\nMatches: {len(matches)}, Mismatches: {len(mismatches)}")
if mismatches:
    print("First 5 mismatched CSV channel_ids:")
    for cid in mismatches[:5]:
        print(f"  {cid}")
