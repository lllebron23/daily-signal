#!/usr/bin/env python3
"""
End-to-end daily briefing builder:
1. Fetch multi-source raw news & research papers
2. Curate, score, deduplicate, and translate to concise Chinese via LLM
3. Write data/YYYY-MM-DD.json, data/latest.json, and update data/index.json
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from curate import curate_all, load_dotenv
from fetch import fetch_all

CST = timezone(timedelta(hours=8))


def main() -> int:
    parser = argparse.ArgumentParser(description="Build daily high-signal briefing JSON.")
    parser.add_argument(
        "--preview-no-llm",
        action="store_true",
        help="Generate raw preview without calling an LLM (useful before setting API keys).",
    )
    parser.add_argument(
        "--reuse-raw",
        action="store_true",
        help="Reuse data/_raw_latest.json instead of fetching network sources again.",
    )
    parser.add_argument(
        "--min-importance",
        type=int,
        default=None,
        help="Override minimum importance score (default from config/sources.json, usually 7).",
    )
    args = parser.parse_args()

    root = Path(__file__).resolve().parent.parent
    load_dotenv(root / ".env")

    cfg_path = root / "config" / "sources.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    min_importance = args.min_importance or int(cfg.get("settings", {}).get("min_importance", 7))

    data_dir = root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    raw_cache = data_dir / "_raw_latest.json"

    if args.reuse_raw and raw_cache.exists():
        print(f"[build] Reusing cached raw data from {raw_cache}")
        fetched = json.loads(raw_cache.read_text(encoding="utf-8"))
    else:
        print("[build] Fetching sources...")
        fetched = fetch_all(cfg_path)
        raw_cache.write_text(json.dumps(fetched, ensure_ascii=False, indent=2), encoding="utf-8")

    ok_sources = sum(1 for s in fetched["source_stats"] if not s["error"] and s["fetched"] > 0)
    total_sources = len(fetched["source_stats"])
    print(f"[build] Fetched {fetched['total_items']} raw items from {ok_sources}/{total_sources} active sources.")

    items, mode, model = curate_all(
        fetched["items"],
        min_importance=min_importance,
        allow_fallback=args.preview_no_llm,
    )

    now_cst = datetime.now(CST)
    date_str = now_cst.strftime("%Y-%m-%d")

    briefing = {
        "date": date_str,
        "generated_at": now_cst.isoformat(timespec="seconds"),
        "mode": mode,
        "model": model,
        "stats": {
            "raw_count": fetched["total_items"],
            "curated_count": len(items),
            "sources_ok": ok_sources,
            "sources_total": total_sources,
        },
        "items": items,
    }

    day_file = data_dir / f"{date_str}.json"
    latest_file = data_dir / "latest.json"
    day_file.write_text(json.dumps(briefing, ensure_ascii=False, indent=2), encoding="utf-8")
    latest_file.write_text(json.dumps(briefing, ensure_ascii=False, indent=2), encoding="utf-8")

    # Update date index (keep newest 60 days)
    index_file = data_dir / "index.json"
    existing_dates: list[str] = []
    if index_file.exists():
        try:
            existing_dates = json.loads(index_file.read_text(encoding="utf-8")).get("dates", [])
        except Exception:
            existing_dates = []
    dates = sorted(set(existing_dates + [date_str]), reverse=True)[:60]
    index_payload = {
        "latest": date_str,
        "updated_at": now_cst.isoformat(timespec="seconds"),
        "dates": dates,
    }
    index_file.write_text(json.dumps(index_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"[build] Done! Mode={mode}, Model={model}, Curated={len(items)} items -> {day_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
