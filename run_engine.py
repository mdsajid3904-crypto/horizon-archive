"""
Horizon Archive - Engine Execution CLI Entrypoint
Supports 5-6h advance pre-generation across multi-region prime slots:
- Slot 1 Asia (03:07 UTC / 09:07 AM BST prep -> Target 09:00 UTC / 03:00 PM BST / 18:00 JST&KST): JA, KO
- Slot 2 West (11:07 UTC / 05:07 PM BST prep -> Target 16:00 UTC / 10:00 PM BST / 17:00 CET / 11:00 EST): EN, ES, DE, FR, PT
- Slot 3 Night/Global (17:07 UTC / 11:07 PM BST prep -> Target 22:00 UTC / 04:00 AM BST): All 7 channels (Mon/Wed 8-12m, Fri 30-40m, else Shorts)
"""

import argparse
from datetime import datetime, timezone, timedelta
from engine.pipeline import pipeline, get_schedule_plan


def main():
    parser = argparse.ArgumentParser(description="Horizon Archive Autonomous Video Engine")
    parser.add_argument(
        "--mode",
        choices=["short", "medium", "deep_dive", "long", "auto"],
        default="auto",
        help="Video format",
    )
    parser.add_argument(
        "--region",
        choices=["auto", "all", "asia", "west", "en"],
        default="auto",
        help="Target channel region subset",
    )
    parser.add_argument("--topic", type=str, default=None, help="Optional custom topic")
    args = parser.parse_args()

    utc_now = datetime.now(timezone.utc)
    bst_now = utc_now + timedelta(hours=6)
    print(f"[*] Engine Boot: UTC={utc_now.strftime('%A %H:%M')} | BST={bst_now.strftime('%A %I:%M %p')}")

    auto_mode, auto_region, target_sched = get_schedule_plan(utc_now)

    selected_mode = auto_mode if args.mode == "auto" else args.mode
    selected_region = auto_region if args.region == "auto" else args.region

    print(
        f"[*] Execution Plan -> Mode: {selected_mode.upper()} | Region: {selected_region.upper()} | "
        f"Target Launch: {target_sched.strftime('%H:%M UTC') if target_sched else 'IMMEDIATE LIVE'}"
    )

    if selected_mode in ["medium", "long"]:
        result = pipeline.run_medium_video_pipeline(
            custom_topic=args.topic, region=selected_region, target_schedule_utc=target_sched
        )
    elif selected_mode == "deep_dive":
        result = pipeline.run_deep_dive_video_pipeline(
            custom_topic=args.topic, region=selected_region, target_schedule_utc=target_sched
        )
    else:
        result = pipeline.run_shorts_pipeline(
            custom_topic=args.topic, region=selected_region, target_schedule_utc=target_sched
        )

    print("\nResult Summary:")
    print(f"Status: {result.get('status')}")
    print(f"Primary Video: {result.get('video_path')}")
    if result.get("thumbnail_path"):
        print(f"Thumbnail: {result.get('thumbnail_path')}")


if __name__ == "__main__":
    main()
