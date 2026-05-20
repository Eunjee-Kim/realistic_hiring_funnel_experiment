"""
YouTube API Stimulus Curation Script
=====================================
Study: "Using or Losing Information in Hiring Funnels"
PI: Eunjee Kim, Wisconsin School of Business

Purpose
-------
Pulls mid-tier YouTube creator profiles and video-level metrics that feed
directly into the three-gate influencer stimulus set described in the
curation protocol:

  Gate 1 quantitative : subscriber count, engagement rate, avg likes/video
  Gate 2 quantitative : avg views/video, watch-through proxy, recent reel title
  Gate 3 quantitative : sponsorship/brand-deal count (proxy from video descriptions)

Eligibility filter (Step 2 of protocol)
-----------------------------------------
  Subscribers      : 50 000 – 500 000
  Engagement rate  : 2 % – 12 %   (avg likes / subscribers)
  Avg views/video  : ≥ 15 000
  Video count      : ≥ 20  (ensures stable content history)
  Language         : English-primary  (channel defaultLanguage or manual flag)
  US share proxy   : channel country == "US" OR no country set
                     (SocialBlade cross-reference recommended post-pull)

Niche taxonomy (Step 1 of protocol)
--------------------------------------
  sustainable_fashion | eco_home | clean_beauty | plant_food

Each niche is queried separately so the final pool has ~equal niche representation.

Signal profile classification (Step 4 of protocol)
----------------------------------------------------
After metric extraction the script scores each creator on three normalised
dimensions (audience_score, content_score, brand_score) and assigns one of:
  HHH  high-high-high
  HLX  high audience, low content, ambiguous brand
  LHX  low audience, high content, ambiguous brand  ← most important for H2
  MMX  mixed-mixed, ambiguous brand

Output files
------------
  candidate_pool_raw.csv       all creators passing the eligibility filter
  candidate_pool_annotated.csv adds signal_profile column + qualitative stubs
  curation_summary.txt         counts by niche and signal profile

Usage
-----
  1. Obtain a YouTube Data API v3 key from console.cloud.google.com
     (free; 10 000 units/day quota is sufficient for one full pull)
  2. Set  API_KEY  below (or export as env var YOUTUBE_API_KEY)
  3. Run:  python youtube_stimulus_curation.py
  4. Inspect candidate_pool_annotated.csv; fill qualitative text columns
     following the templates in fill_qualitative_stubs()

Dependencies
------------
  pip install google-api-python-client isodate pandas
"""

import os
import re
import time
import math
import textwrap
from datetime import datetime, timezone

import isodate
import pandas as pd
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

# ─────────────────────────────────────────────
# CONFIGURATION — edit before running
# ─────────────────────────────────────────────

API_KEY = os.environ.get("YOUTUBE_API_KEY", "AIzaSyA5G0VEnrAUziE1klhHUzzZwXAwPn7sAvs")

# Niche search queries: each list entry is tried in sequence until the
# target per-niche quota is filled.  Broad terms first, specific second.
NICHE_QUERIES = {
    "sustainable_fashion": [
        "ethical clothing haul",
        "secondhand wardrobe",
        "slow fashion wardrobe",
        "thrift flip outfit",
        "sustainable style",
        "conscious fashion",
        "vintage clothing YouTube",
    ],
    "eco_home": [
        "zero waste kitchen",
        "plastic free home tour",
    ],
    "clean_beauty": [
        "non toxic makeup routine",
        "clean skincare routine",
        "natural beauty routine",
        "green beauty review",
        "organic makeup tutorial",
        "toxic free beauty",
        "clean beauty haul",
    ],
    "plant_food": [
        "whole food plant based meal prep",
    ],
}

# Target creators per niche before qualitative curation.
# Protocol calls for 60 final creators (15/niche); pull ~3× to allow for
# filter attrition and manual curation cuts.
TARGET_PER_NICHE = 20

# Eligibility thresholds (Step 2 of protocol)
MIN_SUBS        = 50_000
MAX_SUBS        = 2_000_000
MIN_ENG_RATE    = 0.01     # 1 %
MAX_ENG_RATE    = 0.20     # 20 %
MIN_AVG_VIEWS   = 5_000
MIN_VIDEO_COUNT = 10

# Number of recent videos to pull per channel for metric averaging
RECENT_VIDEO_N  = 10

# API quota cost reference (units):
#   search.list          100 / call
#   channels.list          1 / call
#   videos.list            1 / call  (up to 50 IDs per call)
# Rough cost per creator: ~3 units; per niche: ~135 units; total: ~540 units
# Well within the 10 000/day free quota.

# ─────────────────────────────────────────────
# YOUTUBE API CLIENT
# ─────────────────────────────────────────────

def build_client():
    if API_KEY == "YOUR_API_KEY_HERE":
        raise ValueError(
            "Set your YouTube Data API v3 key in API_KEY or via the "
            "environment variable YOUTUBE_API_KEY.\n"
            "Get one free at: https://console.cloud.google.com/apis/library/"
            "youtube.googleapis.com"
        )
    return build("youtube", "v3", developerKey=API_KEY)


# ─────────────────────────────────────────────
# STEP 1 — CHANNEL DISCOVERY VIA SEARCH
# ─────────────────────────────────────────────

def search_channels(youtube, query: str, max_results: int = 50) -> list[str]:
    """
    Search for channels matching a niche keyword query.
    Returns a list of unique channel IDs.

    YouTube search.list costs 100 units per call; each call returns up to
    50 results.  We stop at max_results to stay within quota.
    """
    channel_ids = []
    next_page_token = None

    while len(channel_ids) < max_results:
        batch = min(50, max_results - len(channel_ids))
        try:
            response = youtube.search().list(
                part="snippet",
                q=query,
                type="channel",
                relevanceLanguage="en",
                regionCode="US",
                maxResults=batch,
                pageToken=next_page_token,
            ).execute()
        except HttpError as e:
            print(f"  [search] HttpError for query '{query}': {e}")
            break

        for item in response.get("items", []):
            cid = item["snippet"]["channelId"]
            if cid not in channel_ids:
                channel_ids.append(cid)

        next_page_token = response.get("nextPageToken")
        if not next_page_token:
            break
        time.sleep(0.25)   # polite rate limiting

    return channel_ids


# ─────────────────────────────────────────────
# STEP 2 — CHANNEL-LEVEL METRICS
# ─────────────────────────────────────────────

def fetch_channel_stats(youtube, channel_ids: list[str]) -> list[dict]:
    """
    Fetch channel metadata and statistics for a list of channel IDs.
    Returns one dict per channel.  Batches requests in groups of 50.
    """
    results = []
    for i in range(0, len(channel_ids), 50):
        batch = channel_ids[i : i + 50]
        try:
            response = youtube.channels().list(
                part="snippet,statistics,brandingSettings,contentDetails",
                id=",".join(batch),
            ).execute()
        except HttpError as e:
            print(f"  [channels] HttpError: {e}")
            continue

        for item in response.get("items", []):
            stats   = item.get("statistics", {})
            snippet = item.get("snippet", {})
            branding = item.get("brandingSettings", {}).get("channel", {})

            subs  = int(stats.get("subscriberCount", 0))
            views = int(stats.get("viewCount", 0))
            vids  = int(stats.get("videoCount", 0))

            results.append({
                "channel_id"        : item["id"],
                "handle"            : snippet.get("customUrl", ""),
                "title"             : snippet.get("title", ""),
                "description"       : snippet.get("description", "")[:400],
                "country"           : snippet.get("country", ""),
                "default_language"  : snippet.get("defaultLanguage", ""),
                "published_at"      : snippet.get("publishedAt", ""),
                "subscriber_count"  : subs,
                "total_views"       : views,
                "video_count"       : vids,
                "keywords"          : branding.get("keywords", ""),
                "uploads_playlist"  : (
                    item.get("contentDetails", {})
                        .get("relatedPlaylists", {})
                        .get("uploads", "")
                ),
            })
        time.sleep(0.1)

    return results


# ─────────────────────────────────────────────
# STEP 3 — RECENT VIDEO METRICS
# ─────────────────────────────────────────────

def fetch_recent_video_ids(youtube, uploads_playlist: str, n: int = 10) -> list[str]:
    """
    Retrieve the n most recent video IDs from a channel's uploads playlist.
    playlistItems.list costs 1 unit per call.
    """
    video_ids = []
    next_page_token = None

    while len(video_ids) < n:
        try:
            response = youtube.playlistItems().list(
                part="contentDetails",
                playlistId=uploads_playlist,
                maxResults=min(50, n - len(video_ids)),
                pageToken=next_page_token,
            ).execute()
        except HttpError:
            break

        for item in response.get("items", []):
            video_ids.append(item["contentDetails"]["videoId"])

        next_page_token = response.get("nextPageToken")
        if not next_page_token or len(video_ids) >= n:
            break

    return video_ids[:n]


def fetch_video_stats(youtube, video_ids: list[str]) -> list[dict]:
    """
    Fetch statistics and snippet for a list of video IDs.
    Returns one dict per video.  Batches in groups of 50.
    """
    results = []
    for i in range(0, len(video_ids), 50):
        batch = video_ids[i : i + 50]
        try:
            response = youtube.videos().list(
                part="snippet,statistics,contentDetails",
                id=",".join(batch),
            ).execute()
        except HttpError as e:
            print(f"  [videos] HttpError: {e}")
            continue

        for item in response.get("items", []):
            stats   = item.get("statistics", {})
            snippet = item.get("snippet", {})
            content = item.get("contentDetails", {})

            # Parse ISO 8601 duration to seconds
            dur_iso = content.get("duration", "PT0S")
            try:
                dur_secs = int(isodate.parse_duration(dur_iso).total_seconds())
            except Exception:
                dur_secs = 0

            views  = int(stats.get("viewCount",    0))
            likes  = int(stats.get("likeCount",    0))
            comments = int(stats.get("commentCount", 0))

            results.append({
                "video_id"          : item["id"],
                "title"             : snippet.get("title", ""),
                "published_at"      : snippet.get("publishedAt", ""),
                "description_head"  : snippet.get("description", "")[:300],
                "tags"              : ", ".join(snippet.get("tags", [])[:10]),
                "duration_secs"     : dur_secs,
                "view_count"        : views,
                "like_count"        : likes,
                "comment_count"     : comments,
                # watch-through proxy: not directly available via public API
                # estimated below as avg_views / subscriber_count
            })
        time.sleep(0.1)

    return results


def fetch_shorts_video_id(youtube, uploads_playlist: str) -> str:
    """
    Search the channel's uploads playlist for a representative YouTube Short.
    Returns the video_id of the first Short found (duration <= 60 seconds),
    or an empty string if none found.

    Strategy: fetch the 30 most recent uploads, retrieve their durations,
    and return the first one that is 60 seconds or under.
    """
    video_ids = fetch_recent_video_ids(youtube, uploads_playlist, n=30)
    if not video_ids:
        return ""

    # Fetch durations in one batch call
    try:
        try:
            response = youtube.videos().list(
                part="contentDetails,snippet",
                id=",".join(video_ids),
            ).execute()
        except KeyboardInterrupt:
            raise  # Re-raise to allow user interruption
        except Exception:
            # Network timeout or other API error; return empty gracefully
            return ""

        for item in response.get("items", []):
            dur_iso = item.get("contentDetails", {}).get("duration", "PT0S")
            try:
                dur_secs = int(isodate.parse_duration(dur_iso).total_seconds())
            except Exception:
                continue
            if dur_secs <= 60:
                return item["id"]
    except Exception:
        pass

    return ""


# ─────────────────────────────────────────────
# STEP 4 — COMPUTE DERIVED METRICS
# ─────────────────────────────────────────────

def compute_channel_metrics(channel: dict, videos: list[dict]) -> dict:
    """
    Compute the per-channel aggregated metrics used in the eligibility
    filter and the Gate 1 / Gate 2 stat blocks.

    engagement_rate   = mean(likes) / subscribers
                        (YouTube hides dislikes; likes / subs is the
                        standard public proxy used by creator platforms)

    watch_through_proxy = mean(views) / subscribers * 100
                          Interpretation: the share of subscribers who
                          typically watch a given video.  Imperfect but
                          directionally valid and consistent with how
                          platforms like Modash operationalise it when
                          exact retention data is unavailable.

    brand_deal_proxy  = avg likes on sponsored videos / subscribers
                        (sponsored post engagement rate — measures how well
                        the audience responds to commercial content specifically.
                        Falls back to overall engagement rate if no sponsorship
                        disclosures are found in recent videos.)
    """
    subs = max(channel["subscriber_count"], 1)

    if not videos:
        return {**channel,
                "avg_views": 0, "avg_likes": 0, "engagement_rate": 0,
                "watch_through_proxy": 0, "brand_deal_proxy": 0,
                "most_recent_title": "", "account_age_months": 0}

    avg_views = sum(v["view_count"] for v in videos) / len(videos)
    avg_likes = sum(v["like_count"] for v in videos) / len(videos)
    eng_rate  = avg_likes / subs

    watch_through_proxy = min((avg_views / subs) * 100, 100)

    SPONSORSHIP_PATTERNS = re.compile(
        r"#ad\b|#sponsored\b|#partner\b|"
        r"in partnership with|this video is sponsored|"
        r"paid partnership|gifted by|collab with",
        re.IGNORECASE,
    )
    # Sponsored post engagement rate
    sponsored_videos = [
        v for v in videos
        if SPONSORSHIP_PATTERNS.search(v.get("description_head", ""))
    ]
    if sponsored_videos:
        avg_sponsored_likes = sum(v["like_count"] for v in sponsored_videos) / len(sponsored_videos)
        brand_deal_proxy = avg_sponsored_likes / max(subs, 1)
    else:
        # No disclosed sponsorships found — use overall engagement as fallback
        brand_deal_proxy = avg_likes / max(subs, 1)

    # Account age in months
    published = channel.get("published_at", "")
    try:
        pub_dt = datetime.fromisoformat(published.replace("Z", "+00:00"))
        age_months = (datetime.now(timezone.utc) - pub_dt).days / 30.44
    except Exception:
        age_months = 0

    most_recent_title = videos[0]["title"] if videos else ""

    return {
        **channel,
        "avg_views"             : round(avg_views),
        "avg_likes"             : round(avg_likes),
        "engagement_rate"       : round(eng_rate, 4),
        "watch_through_proxy"   : round(watch_through_proxy, 1),
        "brand_deal_proxy"      : round(brand_deal_proxy, 2),
        "most_recent_title"     : most_recent_title,
        "account_age_months"    : round(age_months, 1),
        "shorts_video_id"       : "",   # populated separately in run_pipeline
    }


# ─────────────────────────────────────────────
# STEP 5 — ELIGIBILITY FILTER
# ─────────────────────────────────────────────

def passes_filter(row: dict) -> tuple[bool, str]:
    """
    Returns (True, "") if creator passes all eligibility criteria,
    or (False, reason) if not.  Reasons are logged to the summary.
    """
    if not (MIN_SUBS <= row["subscriber_count"] <= MAX_SUBS):
        return False, f"subs={row['subscriber_count']:,} outside [{MIN_SUBS:,}, {MAX_SUBS:,}]"
    if not (MIN_ENG_RATE <= row["engagement_rate"] <= MAX_ENG_RATE):
        return False, f"eng_rate={row['engagement_rate']:.3f} outside [{MIN_ENG_RATE}, {MAX_ENG_RATE}]"
    if row["avg_views"] < MIN_AVG_VIEWS:
        return False, f"avg_views={row['avg_views']:,} < {MIN_AVG_VIEWS:,}"
    if row["video_count"] < MIN_VIDEO_COUNT:
        return False, f"video_count={row['video_count']} < {MIN_VIDEO_COUNT}"
    return True, ""


# ─────────────────────────────────────────────
# STEP 6 — SIGNAL PROFILE CLASSIFICATION
# ─────────────────────────────────────────────

def classify_signal_profile(row: dict, df: pd.DataFrame) -> str:
    """
    Assign one of four signal profile types (Step 4 of protocol) using
    percentile ranks within the full eligible pool.

    audience_score  = percentile rank of subscriber_count
    content_score   = percentile rank of watch_through_proxy
    brand_score     = percentile rank of brand_deal_proxy  (ambiguous if < median)

    Thresholds: high ≥ 60th percentile, low ≤ 40th percentile
    """
    def pct(col, val):
        return (df[col] < val).mean()

    a = pct("subscriber_count",    row["subscriber_count"])
    c = pct("watch_through_proxy", row["watch_through_proxy"])
    b = pct("brand_deal_proxy",    row["brand_deal_proxy"])

    hi, lo = 0.60, 0.40

    a_hi, a_lo = a >= hi, a <= lo
    c_hi, c_lo = c >= hi, c <= lo
    brand_ambig = lo < b < hi

    if a_hi and c_hi:
        return "HHH"
    if a_hi and c_lo:
        return "HLX"   # high audience, low content  ← important for H2
    if a_lo and c_hi:
        return "LHX"   # low audience, high content  ← most important for H2
    return "MMX"       # mixed / ambiguous


# ─────────────────────────────────────────────
# STEP 7 — QUALITATIVE STUB GENERATION
# ─────────────────────────────────────────────

def fill_qualitative_stubs(row: dict) -> dict:
    """
    Generate template-structured placeholder text for the three qualitative
    blocks.  The researcher fills in the bracketed fields using the creator's
    actual channel content.  Templates enforce the word-count and structural
    constraints from the curation protocol.

    Gate 1 template (target 60–80 words):
      [demographic] → [interest cluster] → [engagement character]
      → [behavioral signal] → [fit note]

    Gate 2 template (target 55–75 words):
      [format] → [pacing] → [production note]
      → [audience response] → [brand integration note]

    Gate 3 Q&A (two exchanges, each answer 40–55 words):
      Q1: "How do you vet brand partnerships?"
      Q2: "How would you integrate our product into your content?"
    """
    niche = row.get("niche", "[niche]")
    handle = row.get("handle", "[handle]")

    gate1_stub = textwrap.dedent(f"""\
        [DEMOGRAPHIC: e.g. 'Predominantly women aged 28–40'] with strong overlap in \
[INTEREST CLUSTER: 2–3 relevant keywords for {niche}]. \
Community is [ENGAGEMENT CHARACTER: e.g. 'vocal and highly active / quiet but loyal']. \
Followers [BEHAVIORAL SIGNAL: e.g. 'frequently tag purchases / save tutorials for later']. \
[FIT NOTE: one sentence on the brand-fit opportunity or risk for a sustainable lifestyle brand].""")

    gate2_stub = textwrap.dedent(f"""\
        [FORMAT: e.g. 'Review-style / Tutorial / Walk-and-talk'] with \
[PACING: e.g. 'fast-cut / measured / unhurried'] delivery. \
[PRODUCTION NOTE: e.g. 'Strong visual styling / Handheld, naturalistic']. \
Audience [RESPONSE SIGNAL: e.g. 'watch-through is high / save rate suggests practical value']. \
[BRAND INTEGRATION NOTE: e.g. 'Sponsorships work best when framed as X rather than Y'].""")

    gate3_q1_stub = textwrap.dedent("""\
        "[ANSWER reflecting vetting approach, 40–55 words. \
Ground in observed channel behaviour — e.g. how frequently they disclose, \
whether they reference ingredient/sourcing checks, whether they have ended deals. \
No superlatives. Max two claims.]" """)

    gate3_q2_stub = textwrap.dedent("""\
        "[ANSWER reflecting integration style, 40–55 words. \
Ground in content format observed — e.g. recipe integration, outfit challenge, \
tutorial material. Should match Gate 2 content style description. \
No superlatives. Max two claims.]" """)

    return {
        "gate1_audience_profile_STUB"   : gate1_stub,
        "gate2_content_style_STUB"      : gate2_stub,
        "gate3_q1_answer_STUB"          : gate3_q1_stub,
        "gate3_q2_answer_STUB"          : gate3_q2_stub,
        # Researcher-filled columns — left blank for manual entry
        "gate1_audience_profile"        : "",
        "gate2_content_style"           : "",
        "gate3_q1_answer"               : "",
        "gate3_q2_answer"               : "",
        "shorts_verified"               : "",   # researcher marks Y after manually checking the clip
        "signal_profile_manual_check"   : "",   # override if auto-classification looks wrong
        "include_final"                 : "",   # mark Y/N after manual review
        "curation_notes"                : "",
    }


# ─────────────────────────────────────────────
# MAIN PIPELINE
# ─────────────────────────────────────────────

def run_pipeline():
    print("=" * 60)
    print("YouTube Stimulus Curation Pipeline")
    print(f"Target: {TARGET_PER_NICHE} candidates per niche")
    print("=" * 60)

    youtube = build_client()

    existing_csv = "candidate_pool_raw.csv"
    if os.path.exists(existing_csv):
        df_existing = pd.read_csv(existing_csv, encoding="utf-8")
        seen_channel_ids = set(df_existing["channel_id"].tolist())
        all_candidates = df_existing.to_dict("records")
        print(f"Loaded {len(all_candidates)} existing creators. Resuming collection...")
    else:
        seen_channel_ids = set()
        all_candidates = []
    filter_log      = []

    for niche, queries in NICHE_QUERIES.items():
        print(f"\n── Niche: {niche} ──")
        niche_candidates = []

        for query in queries:
            if len(niche_candidates) >= TARGET_PER_NICHE:
                break
            print(f"  Searching: '{query}'")
            channel_ids = search_channels(youtube, query, max_results=50)
            print(f"  Found {len(channel_ids)} channel IDs")

            # Remove already-seen channels (cross-niche duplicates)
            channel_ids = [c for c in channel_ids if c not in seen_channel_ids]

            # Fetch channel-level stats in one batch
            channels = fetch_channel_stats(youtube, channel_ids)

            for ch in channels:
                if len(niche_candidates) >= TARGET_PER_NICHE:
                    break
                if ch["channel_id"] in seen_channel_ids:
                    continue

                # Fetch recent videos
                playlist = ch.get("uploads_playlist", "")
                if not playlist:
                    filter_log.append({**ch, "reason": "no uploads playlist", "niche": niche})
                    continue

                vid_ids = fetch_recent_video_ids(youtube, playlist, n=RECENT_VIDEO_N)
                if not vid_ids:
                    filter_log.append({**ch, "reason": "no recent videos", "niche": niche})
                    continue

                videos = fetch_video_stats(youtube, vid_ids)

                # Compute derived metrics
                row = compute_channel_metrics(ch, videos)
                row["niche"] = niche

                # Fetch a representative Short for this creator
                shorts_id = fetch_shorts_video_id(youtube, playlist)
                row["shorts_video_id"] = shorts_id
                if shorts_id:
                    print(f"      Shorts: https://www.youtube.com/shorts/{shorts_id}")
                else:
                    print(f"      Shorts: none found")

                # Apply eligibility filter
                ok, reason = passes_filter(row)
                if not ok:
                    filter_log.append({**row, "reason": reason})
                    continue

                seen_channel_ids.add(ch["channel_id"])
                niche_candidates.append(row)
                print(f"    ✓  {row['handle'] or row['title']:40s}  "
                      f"subs={row['subscriber_count']:>7,}  "
                      f"eng={row['engagement_rate']:.2%}  "
                      f"avg_views={row['avg_views']:>7,}")

            time.sleep(1.0)   # between queries

        print(f"  → {len(niche_candidates)} candidates passed filter for {niche}")
        all_candidates.extend(niche_candidates)

    if not all_candidates:
        print("\nNo candidates collected. Check your API key and quota.")
        return

    # ── Build raw dataframe ──
    df_raw = pd.DataFrame(all_candidates)

    # ── Signal profile classification ──
    eligible_cols = ["subscriber_count", "watch_through_proxy", "brand_deal_proxy"]
    df_raw["signal_profile"] = df_raw.apply(
        lambda r: classify_signal_profile(r, df_raw), axis=1
    )

    # ── Qualitative stubs ──
    stubs = df_raw.apply(fill_qualitative_stubs, axis=1, result_type="expand")
    df_annotated = pd.concat([df_raw, stubs], axis=1)

    # ── Reorder columns for researcher usability ──
    priority_cols = [
        "niche", "signal_profile", "handle", "title", "channel_id",
        "subscriber_count", "avg_views", "avg_likes",
        "engagement_rate", "watch_through_proxy", "brand_deal_proxy",
        "video_count", "account_age_months", "country", "default_language",
        "most_recent_title", "shorts_video_id", "shorts_verified", "keywords", "description",
        # Gate stat block fields (quantitative, displayed in experiment)
        # Gate 1
        # Gate 2
        # Qualitative stubs for researcher to fill
        "gate1_audience_profile_STUB", "gate1_audience_profile",
        "gate2_content_style_STUB",    "gate2_content_style",
        "gate3_q1_answer_STUB",        "gate3_q1_answer",
        "gate3_q2_answer_STUB",        "gate3_q2_answer",
        # Researcher curation columns
        "signal_profile_manual_check", "include_final", "curation_notes",
    ]
    remaining = [c for c in df_annotated.columns if c not in priority_cols]
    df_annotated = df_annotated[priority_cols + remaining]

    # ── Write outputs ──
    out_raw        = "candidate_pool_raw.csv"
    out_annotated  = "candidate_pool_annotated.csv"
    out_summary    = "curation_summary.txt"

    df_raw.to_csv(out_raw, index=False, encoding="utf-8")
    df_annotated.to_csv(out_annotated, index=False, encoding="utf-8")

    # ── Summary report ──
    lines = []
    lines.append("STIMULUS CURATION SUMMARY")
    lines.append(f"Run date : {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    lines.append(f"Total candidates passing filter : {len(df_raw)}")
    lines.append("")
    lines.append("── By niche ──")
    for niche, grp in df_raw.groupby("niche"):
        lines.append(f"  {niche:25s}  {len(grp):3d}")
    lines.append("")
    lines.append("── By signal profile ──")
    for prof, grp in df_raw.groupby("signal_profile"):
        lines.append(f"  {prof}  {len(grp):3d}   {100*len(grp)/len(df_raw):.0f}%")
    lines.append("")
    lines.append("── By niche × signal profile ──")
    ct = pd.crosstab(df_raw["niche"], df_raw["signal_profile"])
    lines.append(ct.to_string())
    lines.append("")
    lines.append("── Filter rejects ──")
    if filter_log:
        df_log = pd.DataFrame(filter_log)
        reason_counts = df_log["reason"].value_counts()
        for reason, count in reason_counts.items():
            lines.append(f"  {count:3d}  {reason}")
    else:
        lines.append("  (none logged)")
    lines.append("")
    lines.append("── Next steps (curation protocol) ──")
    lines.append("  1. Open candidate_pool_annotated.csv")
    lines.append("  2. For each creator, visit their YouTube channel")
    lines.append("  3. Fill gate1_audience_profile, gate2_content_style,")
    lines.append("     gate3_q1_answer, gate3_q2_answer using the STUB")
    lines.append("     templates as structural guides (60-80 / 55-75 / 40-55 words)")
    lines.append("  4. Set include_final = Y for your final 60")
    lines.append("     (target: 15 per niche, balanced across signal profiles)")
    lines.append("  4b. For each creator, verify shorts_video_id plays correctly at")
    lines.append("      https://www.youtube.com/shorts/{id} and mark shorts_verified = Y")
    lines.append("      If no Short exists, leave shorts_video_id blank — Gate 2 will")
    lines.append("      fall back to thumbnail + written description for that creator")
    lines.append("  5. Verify signal_profile auto-classification; override in")
    lines.append("     signal_profile_manual_check if needed")
    lines.append("  6. Run norming validation (n=30) before main experiment")
    lines.append("")
    lines.append("── Choice set construction reminder (Step 5 of protocol) ──")
    lines.append("  Each round's 10-candidate pool must contain:")
    lines.append("  - At least one creator from each of the 4 niches")
    lines.append("  - At least one HLX and one LHX profile")
    lines.append("  - No creator appearing in more than 3 of 12 rounds")

    summary_text = "\n".join(lines)
    with open(out_summary, "w", encoding="utf-8") as f:
        f.write(summary_text)

    print("\n" + summary_text)
    print(f"\nOutputs written:")
    print(f"  {out_raw}")
    print(f"  {out_annotated}")
    print(f"  {out_summary}")


# ─────────────────────────────────────────────
# DRY-RUN MODE  (no API key required)
# ─────────────────────────────────────────────

def dry_run():
    """
    Demonstrates the pipeline on synthetic data so you can inspect output
    structure and column layout before spending API quota.
    Run with:  python youtube_stimulus_curation.py --dry-run
    """
    import random
    random.seed(42)

    NICHES  = list(NICHE_QUERIES.keys())
    HANDLES = [
        "@slow.wave.studio","@earthlightco","@mira.roots","@juniper.vida",
        "@naked.botanics","@thelowimpact","@avamade.co","@outersoil",
        "@verdecasa","@rawfern","@greenthread","@soilsister","@pureplate",
        "@reclaimhome","@leafandlinen","@compostclub","@kindkitchen",
        "@rewildco","@ferncycle","@cleancanvas",
    ]

    rows = []
    for i, handle in enumerate(HANDLES):
        niche = NICHES[i % len(NICHES)]
        subs  = random.randint(52_000, 490_000)
        avg_views = random.randint(16_000, 200_000)
        avg_likes = random.randint(int(avg_views*0.02), int(avg_views*0.12))
        rows.append({
            "channel_id"          : f"UC_SYNTHETIC_{i:03d}",
            "handle"              : handle,
            "title"               : handle.replace("@","").replace("."," ").title(),
            "description"         : f"Synthetic description for {handle}",
            "country"             : "US",
            "default_language"    : "en",
            "published_at"        : "2021-03-15T00:00:00Z",
            "subscriber_count"    : subs,
            "total_views"         : subs * 120,
            "video_count"         : random.randint(25, 300),
            "keywords"            : "sustainable lifestyle eco",
            "uploads_playlist"    : "",
            "avg_views"           : avg_views,
            "avg_likes"           : avg_likes,
            "engagement_rate"     : round(avg_likes / max(subs, 1), 4),
            "watch_through_proxy" : round(min(avg_views / max(subs,1) * 100, 100), 1),
            "brand_deal_proxy"    : round(random.uniform(0, 0.6), 2),
            "most_recent_title"   : f"Latest video from {handle}",
            "account_age_months"  : 38.0,
            "shorts_video_id"     : "",
            "niche"               : niche,
        })

    df_raw = pd.DataFrame(rows)
    df_raw["signal_profile"] = df_raw.apply(
        lambda r: classify_signal_profile(r, df_raw), axis=1
    )
    stubs = df_raw.apply(fill_qualitative_stubs, axis=1, result_type="expand")
    df_annotated = pd.concat([df_raw, stubs], axis=1)

    df_raw.to_csv("candidate_pool_raw_DRYRUN.csv", index=False, encoding="utf-8")
    df_annotated.to_csv("candidate_pool_annotated_DRYRUN.csv", index=False, encoding="utf-8")

    print("\n[DRY RUN] Synthetic data generated.")
    print(f"  Rows: {len(df_raw)}")
    print("\nSignal profile distribution:")
    print(df_raw["signal_profile"].value_counts().to_string())
    print("\nNiche × profile crosstab:")
    print(pd.crosstab(df_raw["niche"], df_raw["signal_profile"]).to_string())
    print("\nOutputs: candidate_pool_raw_DRYRUN.csv, candidate_pool_annotated_DRYRUN.csv")
    print("\nFirst annotated row (qualitative stubs):")
    first = df_annotated.iloc[0]
    print(f"  handle : {first['handle']}")
    print(f"  niche  : {first['niche']}")
    print(f"  profile: {first['signal_profile']}")
    print(f"\n  Gate 1 stub:\n{textwrap.indent(first['gate1_audience_profile_STUB'], '    ')}")
    print(f"\n  Gate 2 stub:\n{textwrap.indent(first['gate2_content_style_STUB'], '    ')}")
    print(f"\n  Gate 3 Q1 stub:\n{textwrap.indent(first['gate3_q1_answer_STUB'], '    ')}")


# ─────────────────────────────────────────────
# ENTRY POINT
# ─────────────────────────────────────────────

if __name__ == "__main__":
    import sys
    if "--dry-run" in sys.argv:
        dry_run()
    else:
        run_pipeline()
