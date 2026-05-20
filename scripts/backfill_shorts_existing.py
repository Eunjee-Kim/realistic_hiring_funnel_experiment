import csv
import time
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from youtube_stimulus_curation import build_client, fetch_shorts_video_id

ANNOTATED_CSV = ROOT / "candidate_pool_annotated.csv"
CREATOR_POOL_PY = ROOT / "influencer_hiring_funnel" / "influencer_funnel" / "templates" / "influencer_funnel" / "creator_pool.py"


def load_creator_ids() -> set[str]:
    ns = {}
    with CREATOR_POOL_PY.open(encoding="utf-8") as fh:
        code = fh.read()
    exec(code, ns)
    creators = ns.get("CREATORS", [])
    return {c.get("id", "").strip() for c in creators if c.get("id")}


def save_rows(header: list[str], rows: list[list[str]]) -> None:
    with ANNOTATED_CSV.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)


def main() -> None:
    creator_ids = load_creator_ids()
    print(f"Creator IDs loaded: {len(creator_ids)}")

    with ANNOTATED_CSV.open(encoding="utf-8", newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader)
        rows = list(reader)

    channel_idx = header.index("channel_id")
    playlist_idx = header.index("uploads_playlist")

    shorts_idxs = [
        i
        for i, col in enumerate(header)
        if col == "shorts_video_id" or col.startswith("shorts_video_id.")
    ]
    if not shorts_idxs:
        header.append("shorts_video_id")
        shorts_idxs = [len(header) - 1]
        for row in rows:
            row.append("")

    primary_shorts_idx = shorts_idxs[0]

    youtube = build_client()

    targets = []
    for row_idx, row in enumerate(rows):
        channel_id = (row[channel_idx] if channel_idx < len(row) else "").strip()
        if channel_id not in creator_ids:
            continue

        existing = ""
        for idx in shorts_idxs:
            if idx < len(row):
                val = (row[idx] or "").strip()
                if val:
                    existing = val
                    break
        if existing:
            continue

        playlist = (row[playlist_idx] if playlist_idx < len(row) else "").strip()
        if not playlist:
            continue

        targets.append((row_idx, channel_id, playlist))

    print(f"Rows to backfill: {len(targets)}")

    updated = 0
    checked = 0
    for row_idx, channel_id, playlist in targets:
        checked += 1
        try:
            shorts_id = fetch_shorts_video_id(youtube, playlist)
        except KeyboardInterrupt:
            print("Interrupted by user. Saving progress...")
            save_rows(header, rows)
            raise
        except Exception:
            shorts_id = ""

        if shorts_id:
            row = rows[row_idx]
            if primary_shorts_idx >= len(row):
                row.extend([""] * (primary_shorts_idx - len(row) + 1))
            row[primary_shorts_idx] = shorts_id
            updated += 1
            print(f"[{checked}/{len(targets)}] {channel_id}: {shorts_id}")
        else:
            print(f"[{checked}/{len(targets)}] {channel_id}: none")

        if checked % 5 == 0:
            save_rows(header, rows)
            print("Progress saved")
            time.sleep(0.1)

    save_rows(header, rows)
    print(f"Done. Updated {updated} rows.")


if __name__ == "__main__":
    main()
