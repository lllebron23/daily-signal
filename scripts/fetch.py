#!/usr/bin/env python3
"""
Multi-source concurrent news & paper fetcher (Python stdlib only).
Supports RSS 2.0 / Atom / RDF (RSS 1.0), arXiv API, Hugging Face Daily Papers,
Hacker News API, and WallstreetCN live API.
"""

from __future__ import annotations

import concurrent.futures
import email.utils
import html
import json
import re
import ssl
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36 DailySignal/1.0"
)

TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")
NOISE_BLOCK_RE = re.compile(
    r"<(script|style|noscript|svg|header|footer|nav|aside|form|iframe)[^>]*>.*?</\1>",
    flags=re.IGNORECASE | re.DOTALL,
)
PARA_RE = re.compile(r"<p\b[^>]*>(.*?)</p>", flags=re.IGNORECASE | re.DOTALL)
ARTICLE_RE = re.compile(r"<article\b[^>]*>(.*?)</article>", flags=re.IGNORECASE | re.DOTALL)
MAIN_RE = re.compile(r"<main\b[^>]*>(.*?)</main>", flags=re.IGNORECASE | re.DOTALL)


def clean_text(raw: str | None, max_len: int = 800) -> str:
    if not raw:
        return ""
    text = html.unescape(raw)
    text = TAG_RE.sub(" ", text)
    text = WS_RE.sub(" ", text).strip()
    if len(text) > max_len:
        text = text[: max_len - 1].rstrip() + "…"
    return text


def fetch_article_text(url: str, timeout: int = 12, max_chars: int = 2600) -> str:
    """Best-effort full-text / abstract extractor for selected top stories (stdlib only)."""
    if not url or not url.startswith("http"):
        return ""
    # Skip domains known to hard-block bots or serve pure paywall walls
    lower = url.lower()
    if any(d in lower for d in ("wsj.com", "ft.com", "economist.com", "marketwatch.com")):
        return ""
    try:
        raw = http_get(url, timeout=timeout)
        page = raw.decode("utf-8", errors="replace")
        page = NOISE_BLOCK_RE.sub(" ", page)

        # Prefer <article> or <main> container when present
        scope = page
        m_art = ARTICLE_RE.search(page)
        if m_art and len(m_art.group(1)) > 300:
            scope = m_art.group(1)
        else:
            m_main = MAIN_RE.search(page)
            if m_main and len(m_main.group(1)) > 300:
                scope = m_main.group(1)

        paras: list[str] = []
        total = 0
        for p_html in PARA_RE.findall(scope):
            p = clean_text(p_html, max_len=900)
            # Filter out tiny boilerplate lines (cookie notices, copyright, share prompts)
            if len(p) < 35:
                continue
            p_low = p.lower()
            if any(
                junk in p_low
                for junk in (
                    "cookie",
                    "subscribe",
                    "sign up for",
                    "all rights reserved",
                    "javascript is disabled",
                    "privacy policy",
                    "terms of service",
                )
            ):
                continue
            paras.append(p)
            total += len(p) + 1
            if total >= max_chars:
                break

        joined = "\n".join(paras)
        if len(joined) > max_chars:
            joined = joined[: max_chars - 1].rstrip() + "…"
        return joined
    except Exception:
        return ""


def http_get(url: str, timeout: int = 15) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/rss+xml, application/atom+xml, application/xml, application/json, text/xml, */*",
        },
    )
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        return resp.read()


def parse_datetime(value: str | int | float | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc)
        except Exception:
            return None
    s = str(value).strip()
    if not s:
        return None
    # RFC 2822 (RSS pubDate)
    try:
        dt = email.utils.parsedate_to_datetime(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        pass
    # ISO 8601 (Atom / arXiv / RDF dc:date)
    iso = s.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        pass
    # Common date-only format YYYY-MM-DD
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", s)
    if m:
        try:
            return datetime.strptime(m.group(1), "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except Exception:
            pass
    return None


def local_tag(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1].lower()
    return tag.lower()


def child_text(elem: ET.Element, *names: str) -> str:
    target = {n.lower() for n in names}
    for child in elem:
        if local_tag(child.tag) in target and child.text:
            return child.text.strip()
    return ""


def parse_rss_or_atom(raw_bytes: bytes, source: dict[str, Any], limit: int) -> list[dict[str, Any]]:
    # Strip invalid XML control chars if any
    text = raw_bytes.decode("utf-8", errors="replace")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
    root = ET.fromstring(text)
    root_name = local_tag(root.tag)

    items: list[dict[str, Any]] = []

    if root_name == "feed":
        # Atom feed
        for entry in root:
            if local_tag(entry.tag) != "entry":
                continue
            title = clean_text(child_text(entry, "title"), 240)
            link = ""
            for child in entry:
                if local_tag(child.tag) == "link":
                    href = child.attrib.get("href", "").strip()
                    rel = child.attrib.get("rel", "alternate")
                    if href and (rel == "alternate" or not link):
                        link = href
            summary = clean_text(child_text(entry, "summary", "content"), 1200)
            pub_raw = child_text(entry, "published", "updated")
            pub_dt = parse_datetime(pub_raw)
            if title and link:
                items.append(
                    {
                        "title": title,
                        "url": link,
                        "snippet": summary,
                        "published_at": pub_dt.isoformat() if pub_dt else None,
                        "source_id": source["id"],
                        "source_name": source["name"],
                        "category": source["category"],
                        "region_hint": source.get("region_hint", "全球"),
                    }
                )
            if len(items) >= limit:
                break
    else:
        # RSS 2.0 or RDF (RSS 1.0, e.g. Nature feeds)
        candidates = []
        for elem in root.iter():
            if local_tag(elem.tag) == "item":
                candidates.append(elem)

        for item in candidates[:limit]:
            title = clean_text(child_text(item, "title"), 240)
            link = child_text(item, "link")
            if not link:
                # Some RDF feeds store link in rdf:about attribute
                for k, v in item.attrib.items():
                    if k.lower().endswith("about") and v.startswith("http"):
                        link = v
                        break
            snippet = clean_text(child_text(item, "description", "encoded", "summary"), 1000)
            pub_raw = child_text(item, "pubdate", "date", "published", "updated")
            pub_dt = parse_datetime(pub_raw)
            if title and link:
                items.append(
                    {
                        "title": title,
                        "url": link,
                        "snippet": snippet,
                        "published_at": pub_dt.isoformat() if pub_dt else None,
                        "source_id": source["id"],
                        "source_name": source["name"],
                        "category": source["category"],
                        "region_hint": source.get("region_hint", "全球"),
                    }
                )

    return items


def fetch_wallstreetcn(source: dict[str, Any], timeout: int, limit: int) -> list[dict[str, Any]]:
    data = json.loads(http_get(source["url"], timeout=timeout).decode("utf-8", errors="replace"))
    raw_items = data.get("data", {}).get("items", []) or []
    items: list[dict[str, Any]] = []
    for entry in raw_items:
        score = entry.get("score", 1)
        # Keep higher-signal flashes when available, but keep all if few
        title = clean_text(entry.get("title") or "", 200)
        content = clean_text(entry.get("content_text") or entry.get("content") or "", 480)
        if not title and content:
            # First sentence as title
            first = re.split(r"[。！？\n]", content)[0].strip()
            title = first[:120] if first else content[:100]
        if not title:
            continue
        item_id = entry.get("id")
        uri = entry.get("uri") or (f"https://wallstreetcn.com/livenews/{item_id}" if item_id else "https://wallstreetcn.com/live/global")
        pub_dt = parse_datetime(entry.get("display_time"))
        items.append(
            {
                "title": title,
                "url": uri,
                "snippet": content,
                "published_at": pub_dt.isoformat() if pub_dt else None,
                "source_id": source["id"],
                "source_name": source["name"],
                "category": source["category"],
                "region_hint": source.get("region_hint", "中国"),
                "signal_hint": f"wscn_score={score}",
            }
        )
        if len(items) >= limit:
            break
    return items


def fetch_hn(source: dict[str, Any], timeout: int, limit: int) -> list[dict[str, Any]]:
    ids = json.loads(http_get(source["url"], timeout=timeout).decode("utf-8", errors="replace"))[: min(limit + 8, 30)]

    def _get_item(story_id: int) -> dict[str, Any] | None:
        try:
            raw = http_get(f"https://hacker-news.firebaseio.com/v0/item/{story_id}.json", timeout=min(timeout, 10))
            story = json.loads(raw.decode("utf-8", errors="replace"))
            if not story or story.get("type") != "story" or story.get("dead") or story.get("deleted"):
                return None
            score = story.get("score", 0)
            if score < 60:
                return None
            title = clean_text(story.get("title"), 240)
            url = story.get("url") or f"https://news.ycombinator.com/item?id={story_id}"
            pub_dt = parse_datetime(story.get("time"))
            descendants = story.get("descendants", 0)
            return {
                "title": title,
                "url": url,
                "snippet": f"HN score: {score}, comments: {descendants}. Discussion: https://news.ycombinator.com/item?id={story_id}",
                "published_at": pub_dt.isoformat() if pub_dt else None,
                "source_id": source["id"],
                "source_name": source["name"],
                "category": source["category"],
                "region_hint": source.get("region_hint", "全球"),
                "signal_hint": f"hn_score={score}",
            }
        except Exception:
            return None

    items: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        for res in pool.map(_get_item, ids):
            if res:
                items.append(res)
            if len(items) >= limit:
                break
    return items


def fetch_hf_papers(source: dict[str, Any], timeout: int, limit: int) -> list[dict[str, Any]]:
    data = json.loads(http_get(source["url"], timeout=timeout).decode("utf-8", errors="replace"))
    if not isinstance(data, list):
        return []
    # Sort by upvotes descending so highest community signal papers come first
    def _upvotes(entry: dict[str, Any]) -> int:
        paper = entry.get("paper") or {}
        return int(paper.get("upvotes") or entry.get("upvotes") or 0)

    data.sort(key=_upvotes, reverse=True)
    items: list[dict[str, Any]] = []
    for entry in data[:limit]:
        paper = entry.get("paper") or {}
        paper_id = paper.get("id") or ""
        title = clean_text(entry.get("title") or paper.get("title"), 240)
        summary = clean_text(entry.get("summary") or paper.get("summary") or paper.get("ai_summary"), 1200)
        upvotes = _upvotes(entry)
        pub_dt = parse_datetime(entry.get("publishedAt") or paper.get("publishedAt"))
        url = f"https://huggingface.co/papers/{paper_id}" if paper_id else "https://huggingface.co/papers"
        if title:
            items.append(
                {
                    "title": title,
                    "url": url,
                    "snippet": f"[HF upvotes: {upvotes}] {summary}",
                    "published_at": pub_dt.isoformat() if pub_dt else None,
                    "source_id": source["id"],
                    "source_name": source["name"],
                    "category": source["category"],
                    "region_hint": source.get("region_hint", "全球"),
                    "signal_hint": f"hf_upvotes={upvotes}",
                }
            )
    return items


def fetch_eastmoney(source: dict[str, Any], timeout: int, limit: int) -> list[dict[str, Any]]:
    data = json.loads(http_get(source["url"], timeout=timeout).decode("utf-8", errors="replace"))
    raw_items = (data.get("data") or {}).get("fastNewsList") or []
    cst = timezone(timedelta(hours=8))
    items: list[dict[str, Any]] = []
    for entry in raw_items[:limit]:
        title = clean_text(entry.get("title") or "", 200)
        summary = clean_text(entry.get("summary") or "", 1000)
        if not title and summary:
            title = summary[:100]
        if not title:
            continue
        code = entry.get("code") or ""
        url = f"https://finance.eastmoney.com/a/{code}.html" if code else "https://kuaixun.eastmoney.com/"
        show_time = entry.get("showTime") or ""
        pub_dt = None
        if show_time:
            try:
                pub_dt = datetime.strptime(show_time, "%Y-%m-%d %H:%M:%S").replace(tzinfo=cst).astimezone(timezone.utc)
            except Exception:
                pub_dt = parse_datetime(show_time)
        items.append(
            {
                "title": title,
                "url": url,
                "snippet": summary,
                "published_at": pub_dt.isoformat() if pub_dt else None,
                "source_id": source["id"],
                "source_name": source["name"],
                "category": source["category"],
                "region_hint": source.get("region_hint", "中国"),
                "signal_hint": f"em_color={entry.get('titleColor', 0)}",
            }
        )
    return items


def fetch_one_source(source: dict[str, Any], timeout: int, limit: int) -> tuple[str, list[dict[str, Any]], str | None]:
    stype = source.get("type", "rss")
    try:
        if stype == "wallstreetcn_api":
            items = fetch_wallstreetcn(source, timeout, limit)
        elif stype == "eastmoney_api":
            items = fetch_eastmoney(source, timeout, limit)
        elif stype == "hn_api":
            items = fetch_hn(source, timeout, limit)
        elif stype == "hf_papers_api":
            items = fetch_hf_papers(source, timeout, limit)
        elif stype in ("rss", "arxiv_api"):
            raw = http_get(source["url"], timeout=timeout)
            items = parse_rss_or_atom(raw, source, limit)
        else:
            return source["id"], [], f"unsupported type: {stype}"
        return source["id"], items, None
    except Exception as exc:
        return source["id"], [], str(exc)


def fetch_all(config_path: Path) -> dict[str, Any]:
    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    settings = cfg.get("settings", {})
    timeout = int(settings.get("request_timeout_sec", 15))
    limit = int(settings.get("max_items_per_source", 18))
    max_age_hours = int(settings.get("max_age_hours", 48))

    now = datetime.now(timezone.utc)
    # Give weekly journals / deep tech feeds a wider window (7 days) so top papers aren't dropped
    category_max_age = {
        "politics": timedelta(hours=max_age_hours),
        "finance": timedelta(hours=max_age_hours),
        "tech": timedelta(hours=max(max_age_hours, 120)),
        "papers": timedelta(hours=max(max_age_hours, 168)),
    }

    all_items: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    source_stats: list[dict[str, Any]] = []

    sources = cfg.get("sources", [])
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        futures = [pool.submit(fetch_one_source, src, timeout, limit) for src in sources]
        for src, fut in zip(sources, futures):
            sid, items, err = fut.result()
            kept = 0
            max_delta = category_max_age.get(src["category"], timedelta(hours=max_age_hours))
            if src.get("max_age_hours"):
                max_delta = timedelta(hours=int(src["max_age_hours"]))
            for it in items:
                pub_dt = parse_datetime(it.get("published_at"))
                if pub_dt is not None:
                    age = now - pub_dt
                    if age > max_delta:
                        continue
                norm_url = it["url"].split("#")[0].rstrip("/")
                norm_title = re.sub(r"\W+", "", it["title"].lower())[:80]
                if norm_url in seen_urls or (norm_title and norm_title in seen_titles):
                    continue
                seen_urls.add(norm_url)
                if norm_title:
                    seen_titles.add(norm_title)
                all_items.append(it)
                kept += 1

            source_stats.append(
                {
                    "id": sid,
                    "name": src["name"],
                    "category": src["category"],
                    "fetched": len(items),
                    "kept": kept,
                    "error": err,
                }
            )

    return {
        "fetched_at": now.isoformat(),
        "total_items": len(all_items),
        "source_stats": source_stats,
        "items": all_items,
    }


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    cfg_path = root / "config" / "sources.json"
    result = fetch_all(cfg_path)
    out_path = root / "data" / "_raw_latest.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    ok = sum(1 for s in result["source_stats"] if not s["error"] and s["fetched"] > 0)
    failed = [s for s in result["source_stats"] if s["error"]]
    print(f"[fetch] Sources OK: {ok}/{len(result['source_stats'])}, Total kept items: {result['total_items']}")
    for f in failed:
        print(f"  [warn] {f['name']} ({f['id']}): {f['error']}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
