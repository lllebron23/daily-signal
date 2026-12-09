#!/usr/bin/env python3
"""
AI curation, deduplication, importance scoring, and Chinese translation pipeline.
Uses OpenAI-compatible Chat Completions API via Python stdlib only.
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

CATEGORY_PROMPTS: dict[str, dict[str, Any]] = {
    "politics": {
        "label": "政治与地缘",
        "max_select": 12,
        "criteria": (
            "聚焦世界重大政治、地缘冲突、外交协议、国家安全、重大立法与监管政策。\n"
            "【区域优先级】重点覆盖：美国、中国、欧洲；其他国家/地区（如日韩、中东、俄乌、东南亚、拉美等）"
            "仅在具有跨国重大外溢影响（战争升级、政权更迭、关键航道/能源/供应链冲击、大国博弈）时入选。\n"
            "【严格剔除】社会治安案件（枪击、凶杀、越狱、地方交通事故）、名人八卦、普通政客口水战、琐碎地方新闻。"
        ),
    },
    "finance": {
        "label": "财经与股市",
        "max_select": 14,
        "criteria": (
            "聚焦全球宏观经济、央行货币政策（美联储/欧央行/中国央行/日央行）、重要经济数据（CPI/就业/GDP/PMI）、"
            "美股/A股/港股/欧股重大趋势拐点、行业龙头重磅财报/并购/监管、关税贸易与大宗商品/汇率剧烈波动。\n"
            "【区域优先级】重点覆盖：美国、中国、欧洲；其他市场仅在影响全球流动性或核心产业链时入选。\n"
            "【严格剔除】日常小幅涨跌播报、分析师常规目标价微调、无实质消息的盘面水文、个人理财软文与广告。"
        ),
    },
    "tech": {
        "label": "硬核技术与产业",
        "max_select": 12,
        "criteria": (
            "聚焦具有高技术壁垒或产业格局影响的硬核科技动态：AI/大模型架构与基础设施、计算机系统、半导体/芯片制造与EDA、"
            "电子器件、新能源/核聚变/储能/电网、新材料、量子计算、航空航天与生物工程重大突破。\n"
            "【核心标准】只看重要性和突破性。\n"
            "【严格剔除】消费数码开箱评测、手机配色爆料、常规 App/软件小版本更新、公关通稿、纯营销新闻。"
        ),
    },
    "papers": {
        "label": "前沿论文",
        "max_select": 10,
        "criteria": (
            "聚焦真正具有学术或工程突破性的重磅论文：AI/CS（模型架构、推理、系统、芯片体系结构）、"
            "半导体与微电子、能源（电池、光伏、核能、热电）、先进材料（超导、二维材料、拓扑/功能材料）及 Nature/Science 级重要发现。\n"
            "【核心标准】宁缺毋滥，优先挑选方法范式革新、刷新核心瓶颈、顶刊正刊或社区高热度论文。\n"
            "【严格剔除】常规微调/调参型增量水论文、小数据集刷榜、综述灌水。"
        ),
    },
}

SYSTEM_PROMPT = """你是一位极度克制、专业、眼光挑剔的全球政经与前沿科技主编。
你的读者是一位追求极致高信噪比的专业人士，极度反感标题党、花边新闻、社会琐事、广告软文和水论文。

你的任务是从给定的原始候选条目列表中：
1. **严格按重要性筛选**：按 1~10 分评估重要性，**只保留 >= {min_importance} 分**的条目。宁缺毋滥，若当天大事少，只选 3~5 条即可，绝不凑数。
   - 10 分：改变全球格局或行业范式的里程碑事件
   - 9 分：重大央行决议、大国核心政策/冲突转折、顶刊/顶流划时代技术或论文突破
   - 8 分：美/中/欧核心宏观数据、龙头重磅动态、显著技术或学术突破
   - 7 分：当天值得关注的重要事件或高价值研究
   - <=6 分：直接丢弃
2. **合并同一事件**：若多条候选报道的是同一件事，合并为一条，并在 `source_ids` 中列出所有对应的候选编号。
3. **全简体中文输出**：无论原文是英文还是中文，标题、摘要、影响解读必须使用**干净、客观、克制的简体中文**。禁止感叹号、禁止震惊体、禁止废话套话。专业术语/公司名/模型名/缩写（如 Fed、CPI、CUDA、EUV、Transformer、Nature）可保留常见写法。
4. **结构化 JSON 输出**：严格输出合法 JSON，不要输出任何额外解释文本。格式如下：
{{
  "items": [
    {{
      "title": "不超过36字的干净中文标题",
      "summary": "2~3句核心事实，尽量包含关键数字、主体与结论，总长60~140字",
      "why_it_matters": "1句点出其宏观、市场或技术演进层面的核心影响，20~60字",
      "importance": 8,
      "region": "美国|中国|欧洲|全球|日本|中东|其他（选最贴切的一个）",
      "topic": "2~6字精准细分标签，如 美联储 / 美股 / A股 / 地缘政治 / 贸易关税 / AI模型 / 半导体 / 新能源 / 新材料 / 电子器件 / Nature论文",
      "source_ids": [1, 4]
    }}
  ]
}}
"""


def load_dotenv(env_path: Path) -> None:
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and (key not in os.environ or not os.environ[key].strip()):
            os.environ[key] = val


def normalize_chat_url(base_url: str) -> str:
    url = base_url.strip().rstrip("/")
    if url.endswith("/chat/completions"):
        return url
    if url.endswith("/v1") or re.search(r"/v\d+$", url):
        return url + "/chat/completions"
    return url + "/v1/chat/completions"


def call_llm(
    *,
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    timeout: int = 90,
) -> str:
    endpoint = normalize_chat_url(base_url)
    payload: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.2,
    }
    # Use JSON mode when widely supported (most OpenAI-compatible endpoints support it;
    # fallback automatically without response_format if the provider rejects it)
    payload["response_format"] = {"type": "json_object"}

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
        "User-Agent": "DailySignal/1.0",
    }
    ctx = ssl.create_default_context()

    def _post(body_dict: dict[str, Any]) -> str:
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(body_dict).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        parsed = json.loads(raw)
        choices = parsed.get("choices") or []
        if not choices:
            raise RuntimeError(f"LLM returned no choices: {raw[:400]}")
        msg = choices[0].get("message") or {}
        content = msg.get("content")
        if not content:
            raise RuntimeError(f"LLM returned empty content: {raw[:400]}")
        return str(content)

    try:
        return _post(payload)
    except urllib.error.HTTPError as err:
        err_body = err.read().decode("utf-8", errors="replace")
        # Some endpoints reject response_format=json_object
        if err.code == 400 and "response_format" in err_body.lower():
            payload.pop("response_format", None)
            return _post(payload)
        raise RuntimeError(f"LLM HTTP {err.code}: {err_body[:500]}") from err


def extract_json(text: str) -> dict[str, Any]:
    s = text.strip()
    # Strip <think>...</think> blocks for reasoning models
    s = re.sub(r"<think>.*?</think>", "", s, flags=re.DOTALL).strip()
    # Strip markdown code fences
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", s, flags=re.DOTALL)
    if fence:
        s = fence.group(1)
    else:
        start = s.find("{")
        end = s.rfind("}")
        if start != -1 and end != -1 and end > start:
            s = s[start : end + 1]
    return json.loads(s)


def curate_category(
    category: str,
    raw_items: list[dict[str, Any]],
    *,
    base_url: str,
    api_key: str,
    model: str,
    min_importance: int,
) -> list[dict[str, Any]]:
    if not raw_items:
        return []

    spec = CATEGORY_PROMPTS[category]
    # Limit candidates per category to keep prompt compact & high quality
    candidates = raw_items[:75]

    lines = [
        f"当前板块：{spec['label']}（category={category}）",
        f"最多精选：{spec['max_select']} 条（只保留重要性 >= {min_importance} 分）",
        f"筛选准则：\n{spec['criteria']}\n",
        "以下是候选条目（格式：[编号] [来源] [参考区域] 标题 | 摘要）：",
    ]
    id_map: dict[int, dict[str, Any]] = {}
    for idx, it in enumerate(candidates, start=1):
        id_map[idx] = it
        hint = f" ({it['signal_hint']})" if it.get("signal_hint") else ""
        snippet = (it.get("snippet") or "")[:260]
        lines.append(
            f"[{idx}] [{it['source_name']}{hint}] [{it.get('region_hint', '全球')}] "
            f"{it['title']} | {snippet}"
        )

    sys_prompt = SYSTEM_PROMPT.format(min_importance=min_importance)
    user_prompt = "\n".join(lines)

    last_err: Exception | None = None
    for attempt in range(2):
        try:
            content = call_llm(
                base_url=base_url,
                api_key=api_key,
                model=model,
                system_prompt=sys_prompt,
                user_prompt=user_prompt,
            )
            data = extract_json(content)
            out_items: list[dict[str, Any]] = []
            for entry in data.get("items", []):
                try:
                    imp = int(entry.get("importance", 0))
                except Exception:
                    imp = 0
                if imp < min_importance:
                    continue
                imp = min(max(imp, 1), 10)
                src_ids = entry.get("source_ids") or []
                sources: list[dict[str, str]] = []
                seen_u: set[str] = set()
                latest_pub: str | None = None
                for sid in src_ids:
                    try:
                        orig = id_map.get(int(sid))
                    except Exception:
                        orig = None
                    if not orig:
                        continue
                    if orig["url"] not in seen_u:
                        seen_u.add(orig["url"])
                        sources.append({"name": orig["source_name"], "url": orig["url"]})
                    pub = orig.get("published_at")
                    if pub and (latest_pub is None or pub > latest_pub):
                        latest_pub = pub
                if not sources:
                    continue
                title = str(entry.get("title", "")).strip()
                summary = str(entry.get("summary", "")).strip()
                why = str(entry.get("why_it_matters", "")).strip()
                if not title or not summary:
                    continue
                out_items.append(
                    {
                        "id": f"{category}-{len(out_items)+1}",
                        "category": category,
                        "title": title,
                        "summary": summary,
                        "why_it_matters": why,
                        "importance": imp,
                        "region": str(entry.get("region") or "全球").strip(),
                        "topic": str(entry.get("topic") or spec["label"]).strip(),
                        "published_at": latest_pub,
                        "sources": sources,
                    }
                )
            out_items.sort(key=lambda x: (-x["importance"], x.get("published_at") or ""), reverse=False)
            return out_items[: spec["max_select"]]
        except Exception as exc:
            last_err = exc
            if attempt == 0:
                time.sleep(2)
    raise RuntimeError(f"Category '{category}' curation failed: {last_err}")


def fallback_curate(raw_items: list[dict[str, Any]], max_per_category: int = 10) -> list[dict[str, Any]]:
    """Rule-based preview fallback when no LLM API key is configured yet."""
    grouped: dict[str, list[dict[str, Any]]] = {k: [] for k in CATEGORY_PROMPTS}
    for it in raw_items:
        cat = it.get("category")
        if cat in grouped:
            grouped[cat].append(it)

    result: list[dict[str, Any]] = []
    for cat, items in grouped.items():
        # Prefer items with explicit high signal hints or top journal sources
        def _rank(x: dict[str, Any]) -> tuple[int, str]:
            score = 7
            sid = x.get("source_id", "")
            if sid in ("fed_press", "ecb_press", "nature_main", "nature_energy", "nature_materials", "nature_electronics"):
                score = 9
            elif sid in ("hf_daily_papers", "wallstreetcn_live", "ft_markets", "politico_eu"):
                score = 8
            return (score, x.get("published_at") or "")

        items.sort(key=_rank, reverse=True)
        for idx, it in enumerate(items[:max_per_category], start=1):
            base_score = _rank(it)[0]
            result.append(
                {
                    "id": f"{cat}-{idx}",
                    "category": cat,
                    "title": it["title"],
                    "summary": it.get("snippet") or "（未配置 LLM API，当前展示原始抓取预览）",
                    "why_it_matters": "配置 .env 中的 LLM_API_KEY 并重新运行 build.py 后，将自动完成中文翻译、去重合并、重要性打分与影响解读。",
                    "importance": base_score,
                    "region": it.get("region_hint") or "全球",
                    "topic": it["source_name"],
                    "published_at": it.get("published_at"),
                    "sources": [{"name": it["source_name"], "url": it["url"]}],
                }
            )
    return result


def curate_all(
    raw_items: list[dict[str, Any]],
    *,
    min_importance: int = 7,
    allow_fallback: bool = False,
) -> tuple[list[dict[str, Any]], str, str]:
    base_url = os.environ.get("LLM_BASE_URL", "").strip()
    api_key = os.environ.get("LLM_API_KEY", "").strip()
    model = os.environ.get("LLM_MODEL", "").strip()

    missing = [
        name
        for name, val in (
            ("LLM_BASE_URL", base_url),
            ("LLM_API_KEY", api_key),
            ("LLM_MODEL", model),
        )
        if not val
    ]
    if missing:
        if allow_fallback:
            return fallback_curate(raw_items), "raw_preview", "none"
        env_file = Path(__file__).resolve().parent.parent / ".env"
        raise RuntimeError(
            f"Missing environment variable(s): {', '.join(missing)}. "
            f"Expected in {env_file} (exists={env_file.exists()}) or current shell env, "
            "or pass --preview-no-llm."
        )

    grouped: dict[str, list[dict[str, Any]]] = {k: [] for k in CATEGORY_PROMPTS}
    for it in raw_items:
        cat = it.get("category")
        if cat in grouped:
            grouped[cat].append(it)

    all_curated: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        future_map = {
            pool.submit(
                curate_category,
                cat,
                grouped[cat],
                base_url=base_url,
                api_key=api_key,
                model=model,
                min_importance=min_importance,
            ): cat
            for cat in CATEGORY_PROMPTS
        }
        for fut in concurrent.futures.as_completed(future_map):
            cat = future_map[fut]
            try:
                cat_items = fut.result()
                print(f"[curate] {cat}: selected {len(cat_items)} items (from {len(grouped[cat])} raw)")
                all_curated.extend(cat_items)
            except Exception as exc:
                print(f"[curate][error] {cat}: {exc}", file=sys.stderr)

    # Cross-category URL dedupe (keep higher importance item)
    all_curated.sort(key=lambda x: (-x["importance"], x["category"]))
    final_items: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for it in all_curated:
        urls = {s["url"] for s in it.get("sources", [])}
        if urls and urls.issubset(seen_urls):
            continue
        seen_urls.update(urls)
        final_items.append(it)

    # Re-assign stable IDs
    for idx, it in enumerate(final_items, start=1):
        it["id"] = f"{it['category']}-{idx}"

    return final_items, "llm_curated", model
