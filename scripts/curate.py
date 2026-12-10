#!/usr/bin/env python3
"""
Two-stage AI curation & deep journalism pipeline (Python stdlib only):
  Stage 1: Deduplicate, cluster multi-source items, score importance (1-10), filter >= threshold.
  Stage 1.5: Concurrently fetch readable article full-text / abstracts for selected stories.
  Stage 2: Write full-bodied Chinese news reports + key points + deep AI commentary + structured impact analysis.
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

from fetch import fetch_article_text

CATEGORY_PROMPTS: dict[str, dict[str, Any]] = {
    "politics": {
        "label": "政治与地缘",
        "max_select": 8,
        "criteria": (
            "聚焦世界重大政治、地缘冲突、外交协议、国家安全、重大立法与监管政策。\n"
            "【区域优先级】重点覆盖：美国、中国、欧洲；其他国家/地区（如日韩、中东、俄乌、东南亚、拉美等）"
            "仅在具有跨国重大外溢影响（战争升级、政权更迭、关键航道/能源/供应链冲击、大国博弈）时入选。\n"
            "【严格剔除】社会治安案件（枪击、凶杀、越狱、地方交通事故）、名人八卦、普通政客口水战、琐碎地方新闻。"
        ),
    },
    "finance": {
        "label": "财经与股市",
        "max_select": 10,
        "criteria": (
            "聚焦全球宏观经济、央行货币政策（美联储/欧央行/中国央行/日央行）、重要经济数据（CPI/就业/GDP/PMI）、"
            "美股/A股/港股/欧股重大趋势拐点、行业龙头重磅财报/并购/监管、关税贸易与大宗商品/汇率剧烈波动。\n"
            "【区域优先级】重点覆盖：美国、中国、欧洲；其他市场仅在影响全球流动性或核心产业链时入选。\n"
            "【严格剔除】日常小幅涨跌播报、分析师常规目标价微调、无实质消息的盘面水文、个人理财软文与广告。"
        ),
    },
    "tech": {
        "label": "硬核技术与产业",
        "max_select": 8,
        "criteria": (
            "聚焦具有高技术壁垒或产业格局影响的硬核科技动态：AI/大模型架构与基础设施、计算机系统、半导体/芯片制造与EDA、"
            "电子器件、新能源/核聚变/储能/电网、新材料、量子计算、航空航天与生物工程重大突破。\n"
            "【核心标准】只看重要性和突破性。\n"
            "【严格剔除】消费数码开箱评测、手机配色爆料、常规 App/软件小版本更新、公关通稿、纯营销新闻。"
        ),
    },
    "papers": {
        "label": "前沿论文",
        "max_select": 8,
        "criteria": (
            "聚焦真正具有学术或工程突破性的重磅论文：AI/CS（模型架构、推理、系统、芯片体系结构）、"
            "半导体与微电子、能源（电池、光伏、核能、热电）、先进材料（超导、二维材料、拓扑/功能材料）及 Nature/Science 级重要发现。\n"
            "【核心标准】宁缺毋滥，优先挑选方法范式革新、刷新核心瓶颈、顶刊正刊或社区高热度论文。\n"
            "【严格剔除】常规微调/调参型增量水论文、小数据集刷榜、综述灌水。"
        ),
    },
}

STAGE1_SYSTEM_PROMPT = """你是一位极度克制、专业、眼光挑剔的全球政经与前沿科技主编。
你的读者追求极致高信噪比，极度反感标题党、花边新闻、社会琐事、广告软文和水论文。

这是【第一阶段：严选与聚类】。你的任务是从给定候选条目中：
1. **严格按重要性筛选**：按 1~10 分评估重要性，**只保留 >= {min_importance} 分**的条目。宁缺毋滥，绝不凑数。
   - 10 分：改变全球格局或行业范式的里程碑事件
   - 9 分：重大央行决议、大国核心政策/冲突转折、顶刊/顶流划时代技术或论文突破
   - 8 分：美/中/欧核心宏观数据、龙头重磅动态、显著技术或学术突破
   - 7 分：当天值得关注的重要事件或高价值研究
   - <=6 分：直接丢弃
2. **合并同一事件**：多条候选报道同一件事时合并为一条，并在 `source_ids` 中列出所有对应编号。
3. **输出合法 JSON**（不要输出多余解释）：
{{
  "items": [
    {{
      "title": "不超过36字的干净中文标题",
      "summary": "2句简明事实摘要",
      "importance": 8,
      "region": "美国|中国|欧洲|全球|日本|中东|其他",
      "topic": "2~6字精准细分标签，如 美联储 / 美股 / A股 / 地缘政治 / 贸易关税 / AI模型 / 半导体 / 新能源 / 新材料 / 电子器件 / 量子材料",
      "source_ids": [1, 4]
    }}
  ]
}}
"""

STAGE2_SYSTEM_PROMPT = """你是一位兼具《经济学人》新闻笔法、顶级宏观策略师与前沿科技研究员水准的中文深度主编。
现在进入【第二阶段：深度新闻报道撰写 + AI 专业点评 + 影响传导分析】。

你会收到若干条已通过初筛的重磅事件，每条都附有原始多源素材（含原文抓取正文或论文完整摘要）。
请把每一条写成一篇**内容饱满、有血有肉、像高质量深度新闻 + 研报点评**的中文报道。

写作要求：
1. **忠于事实，严禁编造**：所有数字、人名、机构、时间、实验指标必须严格来自提供的素材，素材未提及的细节不要臆造；若素材有限，可在背景常识范围内做逻辑推演，但不得捏造具体数据。
2. **新闻正文 (`article`) 要像真正的新闻**：
   - 写 **2~3 个自然段**（JSON 字符串数组，每段 90~180 字，总计约 **260~450 字**）。
   - 第 1 段讲清楚核心事件（谁、何时、做了什么、核心数字/结论）；
   - 第 2 段展开来龙去脉、关键细节、各方表态或技术原理与核心实验结果；
   - 第 3 段（如有足够素材）交代历史背景、对照数据或接下来的关键时间节点。
   - 语气冷静、克制、专业，禁止感叹号和标题党。
3. **核心要点 (`key_points`)**：3~4 条短小精悍的要点，提炼最硬核的数据、条款、机制或论文创新点。
4. **AI 深度点评 (`ai_commentary`)**：**130~220 字**。禁止复述新闻正文！要直接给出高信息密度的分析视角：这件事的深层动因是什么？市场或外界容易忽略的暗线/风险在哪里？如果是技术/论文，点评其工程落地难度、与现有路线的代差及商业化瓶颈。
5. **具体影响传导 (`impacts`)**：给出 **2~4 条**具体的“会影响什么”，必须落到具体资产、市场、行业、供应链、国家或技术路线上，禁止泛泛而谈：
   - `target`：具体受影响的对象（4~14字，如“美债收益率与成长股”“A股与港股外资流向”“国产AI芯片与算力供应链”“全固态电池商业化”“欧洲能源与制造业成本”）
   - `direction`：必须从 `利好`、`利空`、`中性分化`、`长期重塑` 中四选一
   - `detail`：具体传导机制、短期/中期可能表现及后续观察指标（45~90字）

严格输出合法 JSON（不要任何 Markdown 外围文字）：
{
  "articles": [
    {
      "story_key": "传入的 story_key 原样返回",
      "title": "精准克制的中文新闻标题（<=36字）",
      "lead": "一句话核心导语，概括全貌与最核心结论（40~75字）",
      "article": [
        "第一段新闻正文...",
        "第二段新闻正文...",
        "第三段新闻正文..."
      ],
      "key_points": [
        "要点1...",
        "要点2...",
        "要点3..."
      ],
      "ai_commentary": "AI深度点评（130~220字）...",
      "impacts": [
        {
          "target": "受影响的具体市场/行业/领域",
          "direction": "利空",
          "detail": "具体影响传导逻辑与观察点（45~90字）..."
        }
      ]
    }
  ]
}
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
    timeout: int = 120,
    temperature: float = 0.25,
) -> str:
    endpoint = normalize_chat_url(base_url)
    payload: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": temperature,
        "response_format": {"type": "json_object"},
    }

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
        "User-Agent": "DailySignal/2.0",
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
        if err.code == 400 and "response_format" in err_body.lower():
            payload.pop("response_format", None)
            return _post(payload)
        raise RuntimeError(f"LLM HTTP {err.code}: {err_body[:500]}") from err


def extract_json(text: str) -> dict[str, Any]:
    s = text.strip()
    s = re.sub(r"<think>.*?</think>", "", s, flags=re.DOTALL).strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", s, flags=re.DOTALL)
    if fence:
        s = fence.group(1)
    else:
        start = s.find("{")
        end = s.rfind("}")
        if start != -1 and end != -1 and end > start:
            s = s[start : end + 1]
    return json.loads(s)


def stage1_select_category(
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
    candidates = raw_items[:75]

    lines = [
        f"当前板块：{spec['label']}（category={category}）",
        f"最多精选：{spec['max_select']} 条（只保留重要性 >= {min_importance} 分）",
        f"筛选准则：\n{spec['criteria']}\n",
        "候选条目（[编号] [来源] [参考区域] 标题 | 摘要）：",
    ]
    id_map: dict[int, dict[str, Any]] = {}
    for idx, it in enumerate(candidates, start=1):
        id_map[idx] = it
        hint = f" ({it['signal_hint']})" if it.get("signal_hint") else ""
        snippet = (it.get("snippet") or "")[:300]
        lines.append(
            f"[{idx}] [{it['source_name']}{hint}] [{it.get('region_hint', '全球')}] "
            f"{it['title']} | {snippet}"
        )

    sys_prompt = STAGE1_SYSTEM_PROMPT.format(min_importance=min_importance)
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
                temperature=0.2,
            )
            data = extract_json(content)
            selected: list[dict[str, Any]] = []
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
                raw_refs: list[dict[str, Any]] = []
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
                        raw_refs.append(orig)
                    pub = orig.get("published_at")
                    if pub and (latest_pub is None or pub > latest_pub):
                        latest_pub = pub
                if not sources:
                    continue
                title = str(entry.get("title", "")).strip()
                summary = str(entry.get("summary", "")).strip()
                if not title:
                    continue
                selected.append(
                    {
                        "category": category,
                        "title": title,
                        "summary": summary,
                        "importance": imp,
                        "region": str(entry.get("region") or "全球").strip(),
                        "topic": str(entry.get("topic") or spec["label"]).strip(),
                        "published_at": latest_pub,
                        "sources": sources,
                        "_raw_refs": raw_refs,
                    }
                )
            selected.sort(key=lambda x: (-x["importance"], x.get("published_at") or ""))
            return selected[: spec["max_select"]]
        except Exception as exc:
            last_err = exc
            if attempt == 0:
                time.sleep(2)
    raise RuntimeError(f"Stage 1 '{category}' failed: {last_err}")


def enrich_full_text(stories: list[dict[str, Any]]) -> None:
    """Concurrently fetch full-text excerpts for up to 2 readable sources per selected story."""
    jobs: list[tuple[dict[str, Any], str, str]] = []
    for st in stories:
        st["_fulltexts"] = []
        picked = 0
        for src in st.get("sources", []):
            url = src.get("url", "")
            low = url.lower()
            if any(d in low for d in ("wsj.com", "ft.com", "economist.com", "marketwatch.com")):
                continue
            jobs.append((st, src.get("name", ""), url))
            picked += 1
            if picked >= 2:
                break

    def _run(job: tuple[dict[str, Any], str, str]) -> tuple[dict[str, Any], str, str]:
        st, name, url = job
        txt = fetch_article_text(url, timeout=10, max_chars=2200)
        return st, name, txt

    ok_count = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        for st, name, txt in pool.map(_run, jobs):
            if txt and len(txt) >= 120:
                st["_fulltexts"].append({"source": name, "text": txt})
                ok_count += 1
    print(f"[enrich] Extracted full text for {ok_count}/{len(jobs)} source pages across {len(stories)} stories.")


def stage2_write_batch(
    batch: list[dict[str, Any]],
    *,
    base_url: str,
    api_key: str,
    model: str,
) -> dict[str, dict[str, Any]]:
    blocks: list[str] = []
    for st in batch:
        cat_label = CATEGORY_PROMPTS.get(st["category"], {}).get("label", st["category"])
        block_lines = [
            f"=== STORY_KEY: {st['_story_key']} ===",
            f"板块：{cat_label} | 地区：{st['region']} | 标签：{st['topic']} | 重要度：{st['importance']}/10",
            f"初选标题：{st['title']}",
            f"初选摘要：{st['summary']}",
            "【多源原始标题与摘要】",
        ]
        for ref in st.get("_raw_refs", [])[:6]:
            block_lines.append(f"- [{ref['source_name']}] {ref['title']} :: {(ref.get('snippet') or '')[:900]}")

        fulltexts = st.get("_fulltexts") or []
        if fulltexts:
            block_lines.append("【抓回的原文正文节选】")
            for ft in fulltexts[:2]:
                block_lines.append(f"<{ft['source']}>\n{ft['text'][:2000]}\n</{ft['source']}>")
        blocks.append("\n".join(block_lines))

    user_prompt = (
        f"请为以下 {len(batch)} 条重磅事件分别撰写深度中文新闻报道、核心要点、AI深度点评与具体影响传导分析。\n\n"
        + "\n\n".join(blocks)
    )

    last_err: Exception | None = None
    for attempt in range(2):
        try:
            content = call_llm(
                base_url=base_url,
                api_key=api_key,
                model=model,
                system_prompt=STAGE2_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                timeout=120,
                temperature=0.3,
            )
            data = extract_json(content)
            out: dict[str, dict[str, Any]] = {}
            for art in data.get("articles", []):
                key = str(art.get("story_key") or "").strip()
                if key:
                    out[key] = art
            if out:
                return out
            raise RuntimeError("Stage 2 returned empty articles map")
        except Exception as exc:
            last_err = exc
            if attempt == 0:
                time.sleep(2)
    print(f"[stage2][warn] Batch failed, keeping stage1 summary: {last_err}", file=sys.stderr)
    return {}


def normalize_impacts(raw_impacts: Any) -> list[dict[str, str]]:
    if not isinstance(raw_impacts, list):
        return []
    valid_dirs = {"利好", "利空", "中性分化", "长期重塑"}
    out: list[dict[str, str]] = []
    for item in raw_impacts:
        if not isinstance(item, dict):
            continue
        target = str(item.get("target") or "").strip()
        direction = str(item.get("direction") or "中性分化").strip()
        detail = str(item.get("detail") or "").strip()
        if direction not in valid_dirs:
            if "利好" in direction or "正" in direction:
                direction = "利好"
            elif "利空" in direction or "负" in direction:
                direction = "利空"
            elif "重塑" in direction or "长期" in direction:
                direction = "长期重塑"
            else:
                direction = "中性分化"
        if target and detail:
            out.append({"target": target, "direction": direction, "detail": detail})
    return out[:4]


def fallback_curate(raw_items: list[dict[str, Any]], max_per_category: int = 8) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {k: [] for k in CATEGORY_PROMPTS}
    for it in raw_items:
        cat = it.get("category")
        if cat in grouped:
            grouped[cat].append(it)

    result: list[dict[str, Any]] = []
    for cat, items in grouped.items():
        def _rank(x: dict[str, Any]) -> tuple[int, str]:
            score = 7
            sid = x.get("source_id", "")
            if sid in ("fed_press", "ecb_press", "nature_main", "nature_energy", "nature_materials", "nature_electronics"):
                score = 9
            elif sid in ("hf_daily_papers", "ft_markets", "wsj_markets", "politico_eu"):
                score = 8
            return (score, x.get("published_at") or "")

        items.sort(key=_rank, reverse=True)
        for idx, it in enumerate(items[:max_per_category], start=1):
            base_score = _rank(it)[0]
            snippet = it.get("snippet") or "（未配置 LLM API，当前展示原始抓取预览）"
            result.append(
                {
                    "id": f"{cat}-{idx}",
                    "category": cat,
                    "title": it["title"],
                    "lead": snippet[:140],
                    "summary": snippet[:140],
                    "article": [snippet],
                    "key_points": [],
                    "ai_commentary": "配置 .env 中的 LLM_API_KEY 后将自动抓取原文并生成完整中文新闻正文、AI 深度点评与影响传导分析。",
                    "impacts": [],
                    "why_it_matters": "未启用 AI 点评。",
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

    # Stage 1: Select & cluster per category in parallel
    stage1_items: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        future_map = {
            pool.submit(
                stage1_select_category,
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
                print(f"[stage1] {cat}: selected {len(cat_items)} items (from {len(grouped[cat])} raw)")
                stage1_items.extend(cat_items)
            except Exception as exc:
                print(f"[stage1][error] {cat}: {exc}", file=sys.stderr)

    # Cross-category URL dedupe (keep higher importance item)
    stage1_items.sort(key=lambda x: (-x["importance"], x["category"]))
    deduped: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for it in stage1_items:
        urls = {s["url"] for s in it.get("sources", [])}
        if urls and urls.issubset(seen_urls):
            continue
        seen_urls.update(urls)
        it["_story_key"] = f"s{len(deduped)+1}"
        deduped.append(it)

    # Stage 1.5: Fetch readable full text for selected stories
    enrich_full_text(deduped)

    # Stage 2: Deep journalism + AI commentary + impact analysis (batches of 3, parallel)
    batch_size = 3
    batches = [deduped[i : i + batch_size] for i in range(0, len(deduped), batch_size)]
    enriched_map: dict[str, dict[str, Any]] = {}

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futures = [
            pool.submit(
                stage2_write_batch,
                b,
                base_url=base_url,
                api_key=api_key,
                model=model,
            )
            for b in batches
        ]
        for idx, fut in enumerate(concurrent.futures.as_completed(futures), start=1):
            res = fut.result()
            enriched_map.update(res)
            print(f"[stage2] Completed batch {idx}/{len(batches)} (+{len(res)} deep articles)")

    # Merge Stage 1 + Stage 2 into final clean schema
    final_items: list[dict[str, Any]] = []
    for idx, st in enumerate(deduped, start=1):
        deep = enriched_map.get(st["_story_key"]) or {}
        title = str(deep.get("title") or st["title"]).strip()
        lead = str(deep.get("lead") or st["summary"]).strip()

        raw_article = deep.get("article")
        if isinstance(raw_article, list):
            article_paras = [str(p).strip() for p in raw_article if str(p).strip()]
        elif isinstance(raw_article, str) and raw_article.strip():
            article_paras = [p.strip() for p in raw_article.split("\n") if p.strip()]
        else:
            article_paras = [st["summary"]] if st["summary"] else []

        raw_kps = deep.get("key_points")
        key_points = [str(k).strip() for k in raw_kps if str(k).strip()][:5] if isinstance(raw_kps, list) else []

        commentary = str(deep.get("ai_commentary") or "").strip()
        impacts = normalize_impacts(deep.get("impacts"))

        final_items.append(
            {
                "id": f"{st['category']}-{idx}",
                "category": st["category"],
                "title": title,
                "lead": lead,
                "summary": lead,
                "article": article_paras,
                "key_points": key_points,
                "ai_commentary": commentary,
                "impacts": impacts,
                "why_it_matters": commentary[:120] if commentary else "",
                "importance": st["importance"],
                "region": st["region"],
                "topic": st["topic"],
                "published_at": st["published_at"],
                "sources": st["sources"],
            }
        )

    return final_items, "llm_curated", model
