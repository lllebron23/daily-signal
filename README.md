# 要闻简报 · Daily Signal

极简、无广告、高信噪比的独立个人新闻与论文简报站。

## 核心特点

* **零第三方依赖**：后端抓取、AI 精筛与本地预览全部基于 Python 3 标准库，前端为纯静态 HTML/CSS/JS。
* **只看重要性**：LLM 按 1~10 分严格过滤，自动合并同事件、剔除花边/社会治安/日常盘面水文/灌水论文，只保留 `>= 7` 分的真正大事。
* **四大核心板块**：
  * **政治**：美、中、欧为主，其余国家仅重大跨国影响事件入选
  * **财经·股市**：美联储/欧央行/中国宏观与美股/A股/欧股核心动态
  * **硬核技术**：AI/CS、半导体、电子、新能源、新材料等硬科技突破
  * **前沿论文**：Hugging Face Daily Papers + Nature / Nature Electronics / Nature Materials / Nature Energy + arXiv 精选
* **100% 干净中文**：统一提炼克制干练的简体中文标题、事实摘要与“为何重要”影响解读，保留多源原文链接。

## 快速使用（本地）

1. 复制 `.env.example` 为 `.env`，填入你的大模型 API（任意 OpenAI 协议兼容接口：DeepSeek / OpenAI / Gemini / 阿里百炼等）：
   ```env
   LLM_BASE_URL=https://api.deepseek.com/v1
   LLM_API_KEY=sk-你的密钥
   LLM_MODEL=deepseek-chat
   ```
2. 抓取并生成当日简报：
   ```powershell
   python scripts/build.py
   ```
3. 启动极简网页：
   ```powershell
   python scripts/serve.py --open
   ```
   浏览器打开 `http://127.0.0.1:8787` 即可阅读。

## 零成本自动托管（GitHub Pages）

1. 将本项目推送到你的 GitHub 仓库。
2. 在仓库 **Settings → Secrets and variables → Actions** 添加 3 个 Secret：
   * `LLM_BASE_URL`
   * `LLM_API_KEY`
   * `LLM_MODEL`
3. 在 **Settings → Pages** 中将 Source 设为 `Deploy from a branch` → `main` 分支 `/ (root)`。
4. 工作流 `.github/workflows/update.yml` 会每天北京时间 `07:30` 与 `19:30` 自动抓取、AI 精筛翻译并更新网页，也可以随时在 Actions 页面手动点 **Run workflow** 立即刷新。

## 自定义信源与阈值

* 增删 RSS / API 信源或调整默认最低重要性分数：编辑 `config/sources.json`。
* 调整筛选口味与打分标准：编辑 `scripts/curate.py` 中的 `CATEGORY_PROMPTS` 与 `SYSTEM_PROMPT`。
