# Indie Skills

面向独立开发者的通用 AI 技能库，沉淀自微信公众号「[一指望月](https://mp.weixin.qq.com/s/0pgQNC4ezaLQZxgKJle3mg)」与 [Global Indie Hub](https://www.globalindiehub.com/) 的出海建站与增长实践。

仓库中的每个技能都以标准化的 `SKILL.md` 为核心载体（按需附带独立的辅助脚本），不绑定单一厂商或客户端，可在 **Claude**、**Codex**、**Grok** 以及其他支持 Markdown 上下文的 AI 工具中使用。

## 已收录技能

| 技能 | 说明 | 核心文件 / 参考 |
| --- | --- | --- |
| [site-analytics](skills/site-analytics/SKILL.md) | 为独立站与 SaaS 接入、检查或排查 Google Analytics 4、Google Tag Manager、Google Search Console 和 Microsoft Clarity；严格区分代码配置、浏览器请求与平台后台确认，排查漏报和重复计数。 | Skill：[SKILL.md](skills/site-analytics/SKILL.md)<br>参考：[一指望月文章](https://mp.weixin.qq.com/s/0pgQNC4ezaLQZxgKJle3mg) |
| [backlink-discovery](skills/backlink-discovery/SKILL.md) | 按产品关键词与行业词自动挖掘海外独立站外链机会（免费导航目录、开放评论博客、客座投稿），结合 DR 与流量过滤打分去重，管理浏览器提交流程与每日定量提交，输出标准化 CSV 状态报告。 | Skill：[SKILL.md](skills/backlink-discovery/SKILL.md)<br>代码：[discover_backlinks_combined.py](skills/backlink-discovery/scripts/discover_backlinks_combined.py)<br>参考：[Global Indie Hub 文章](https://www.globalindiehub.com/skills/backlinks/) |
| [source-data-pipeline](skills/source-data-pipeline/SKILL.md) | 面向信源平台的数据来源审计、逐站采集可行性分析、403/登录等阻断记录、增量抓取与断点恢复、实体关联、字段清洗和 AI 可读 JSONL 交付；以用户审计和来源许可为前置条件。 | Skill：[SKILL.md](skills/source-data-pipeline/SKILL.md)<br>校验器：[validate_dataset.py](skills/source-data-pipeline/scripts/validate_dataset.py)<br>参考：[source-ranking-review.md](skills/source-data-pipeline/references/source-ranking-review.md) |

### `backlink-discovery`：Skill 与 Python 代码分工

外链自动化方案由 **Skill 规范** 与 **Python 发现代码** 两部分配合组成（详见 [实战文章](https://www.globalindiehub.com/skills/backlinks/)）：

- **Skill 规范（[skills/backlink-discovery/SKILL.md](skills/backlink-discovery/SKILL.md)）**：约束 AI 代理的完整作业边界——包括占位符参数替换、页面真实可提交性二次核验（识别真实免费目录与可见开放评论框、排除收费收录、不绕过隐藏表单与验证码）、浏览器逐站填表/评论、每日成功条数上限控制（如单站每日 10 条，避免异常外链增长被 Google 惩罚）以及标准化 CSV 状态记录与汇报。
- **Python 发现代码（[skills/backlink-discovery/scripts/discover_backlinks_combined.py](skills/backlink-discovery/scripts/discover_backlinks_combined.py)）**：只负责“发现、过滤与评分”，不执行任何表单提交或发帖。脚本会自动拼接三类 Google 高级搜索语法（`inurl:blog "leave a reply"`、`inurl:resources` / `"submit"`、`"write for us"` 等），按注册域名去重并剔除噪音大站，调用接口查询域名 DR 与月访问量（默认通过 `RAPIDAPI_KEY` 调用 Universal SERP API、Best Ahrefs Scraper 与 Similarweb Data，也兼容 `SERPAPI_API_KEY` / `AHREFS_API_KEY` / `DATAFORSEO_*`），抓取页面预判类型与免费/付费状态，最终按综合得分输出 `opportunities_<日期>.csv`（支持 `--quota-log` 记录接口剩余额度、`--lookup` 单独查询指定域名指标）。

> 目录说明：仓库只保留跨 AI 纯通用的文件——`skills/<skill-name>/SKILL.md` 为完整工作流与验收规范，`scripts/` 下为按需配套的可执行代码（如 `discover_backlinks_combined.py`，依赖 `pip install requests`）。

## 两种使用方式

根据你使用的 AI 工具形态，可以通过以下两种方式接入本仓库的技能：

1. **原生加载**：把技能目录放入工具约定的本地 `skills/` 目录（或在客户端设置中导入技能包）。工具会先读取 `SKILL.md` 顶部的 `name` 与 `description`，在匹配任务或收到显式指令时自动按需加载完整规范及 `scripts/` 下的脚本。适用于 **Claude Code**、**Codex** 等原生支持 Agent Skills 规范的工具。
2. **手动提供 `SKILL.md`**：直接将目标技能的 `SKILL.md`（以及 `scripts/` 下的配套脚本）作为附件上传、粘贴到对话开头，或放入项目知识库 / System Prompt 中，再附上具体任务。适用于 **Grok** 等不直接扫描本地技能目录的对话/自动化工具、各类网页端临时会话以及 API 调用。

## 各平台用法

### Claude

- **原生加载（Claude Code）**
  将所需技能（或整个 `skills/` 下的目录）复制到全局目录 `~/.claude/skills/`（或当前项目的 `.claude/skills/`）。若本地已有同名技能，请先比对修改：
  ```sh
  mkdir -p ~/.claude/skills
  cp -Rn skills/site-analytics skills/backlink-discovery ~/.claude/skills/
  ```
  在工程中启动 Claude Code 后，可通过 `/site-analytics`、`/backlink-discovery` 显式调用，或直接用自然语言描述需求由 Claude 自动触发。若使用开启了 Skills 功能的 Claude 桌面端或网页端，也可将对应技能目录打包为 `.zip` 在设置中上传启用。

- **手动提供 `SKILL.md`（Claude 网页会话 / Projects）**
  在不便配置本地目录时，可将对应技能的 `SKILL.md`（及配套脚本）添加到 Claude Project 的项目知识库（Project Knowledge）以长期复用，或在单次对话中直接上传文件后再输入任务。

### Codex

- **原生加载（Codex CLI / Codex 应用）**
  将所需技能复制到全局目录 `~/.codex/skills/`（或当前项目的 `.agents/skills/`）。若本地已有同名技能，请先比对修改：
  ```sh
  mkdir -p ~/.codex/skills
  cp -Rn skills/site-analytics skills/backlink-discovery ~/.codex/skills/
  ```
  在目标工程中，可使用 `$site-analytics`、`$backlink-discovery` 显式调用，或直接用自然语言描述任务触发。

- **手动提供 `SKILL.md`（网页临时会话）**
  在未挂载本地技能目录的对话环境中，直接上传或粘贴目标技能的 `SKILL.md`（需要跑发现脚本时一并上传脚本），再提供相关代码文件、环境变量配置或公开网址即可执行。

### Grok

- **手动提供 `SKILL.md`（Grok 网页 / App / Grok Bot / Workspaces / xAI API）**
  Grok 不直接读取本机 `~/.claude/skills` 或 `~/.codex/skills` 目录，推荐通过手动提供 `SKILL.md` 使用：
  1. **单次对话或自动化任务（如外链每日定时提交）**：在会话中上传目标技能的 `SKILL.md`（使用 `backlink-discovery` 时同时上传 `skills/backlink-discovery/scripts/discover_backlinks_combined.py`，并提前在运行环境中配置好 `RAPIDAPI_KEY`），附上你的站点域名、关键词、联系邮箱以及每日提交上限（例如每天 10 条）。
  2. **长期复用**：将 `SKILL.md` 上传至 Grok Workspace / Project 的参考文件或自定义指令中，或在 xAI API 调用里放入 `system` 消息，后续直接发送具体网站或外链任务即可。

## 使用示例

### 1. 网站分析接入（`site-analytics`）

- **原生加载（Claude Code 用 `/site-analytics`，Codex 用 `$site-analytics`）：**
  > 使用 site-analytics 只读检查当前网站，列出已接入的工具、重复统计风险和还不能确认的项目。
  >
  > 使用 site-analytics 为当前项目补齐 GA4 和 Clarity，复用现有 GTM 容器，在本地验证，先不发布。

- **手动提供 `SKILL.md`（如 Grok 或网页对话）：**
  > 请严格按照我上传的 `SKILL.md` 规范，只读检查 `https://example.com`（及附上的布局代码），列出已检出的分析工具、潜在重复计数风险，以及没有后台权限无法核实的项目。

  *注：平台端验证需要相应账号权限。仅提供公开网址时，AI 可以检查前端配置与页面实际发出的请求，但不会在未验证后台的情况下声称平台已成功接收数据。*

### 2. 外链发现与提交（`backlink-discovery`）

运行外链发现代码前请确保已安装 `requests`（`pip install requests`），并通过环境变量 `RAPIDAPI_KEY` 提供密钥（不要把密钥直接写进提示词或代码）。

- **单独运行 Python 发现代码（仅挖掘与打分，输出 CSV）：**
  ```sh
  export RAPIDAPI_KEY="你的_RapidAPI_Key"
  python3 skills/backlink-discovery/scripts/discover_backlinks_combined.py \
    --keyword "affordable keywords" \
    --niche "seo" \
    --site-url "https://example.com" \
    --pages 1 \
    --output opportunities.csv \
    --quota-log quota_log.jsonl
  ```

- **原生加载（Claude Code 用 `/backlink-discovery`，Codex 用 `$backlink-discovery`）：**
  > 使用 backlink-discovery 为 `https://example.com`（产品词 `ai image generator`，行业词 `ai`）先试跑 1 页外链发现脚本，按 DR ≥ 20、月访问 ≥ 500 筛选并生成今日 CSV，列出可免费提交的目录与开放评论的博客。

- **手动提供 `SKILL.md` + 脚本（如 Grok Bot 自动化任务）：**
  > 我已上传 `SKILL.md` 和 `discover_backlinks_combined.py`（环境已配置 `RAPIDAPI_KEY`）。目标站点：`https://example.com`，站点名：`ExampleAI`，关键词：`affordable keywords`，行业词：`seo`，联系邮箱：`hello@example.com`，每日目标：`10` 条。请按 `SKILL.md` 流程先发现并筛选合格的免费目录与相关博客，逐个在浏览器完成免费提交并输出今日 CSV 与汇总报告。

## 许可证

本项目采用 [MIT License](LICENSE) 开源。
