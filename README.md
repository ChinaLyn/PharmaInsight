# PharmaInsight

从 KRAS 调研计划到跨角色审核，追踪报告如何退回、修订与归档。

[配置自己的 API Key 或本地模型](#配置自己的模型)

[![点击播放 PharmaInsight 项目演示](demo/cover.jpg)](https://chinalyn.github.io/PharmaInsight/)

**[▶ 在线播放 · 04:25](https://chinalyn.github.io/PharmaInsight/)** · [下载 MP4](https://github.com/ChinaLyn/PharmaInsight/raw/refs/heads/main/demo/PharmaInsight.mp4) · [演示目录](demo/)

面向医药企业研发战略与竞争情报场景，基于受约束的动态任务规划与模块化 Agent Skill 架构，融合临床试验、科研文献、企业财报及商业授权四维公开数据，通过结构化意图理解、混合检索、跨源证据校验与研究记忆，实现全球研发趋势、中国参与格局、企业研发投入及授权交易分析，支持跨角色协同调研、人工审核、报告版本管理与归档。

[技术报告](技术报告.md) · [演示案例](demo/README.md) · [归档报告](demo/PharmaInsight-report.pdf) · [评测结果与失败分析](evals/README.md)

## 运行方式

在项目根目录执行以下命令（Python 3.10+，工作台无需第三方包）：

**macOS / Linux：**
```bash
python3 --version
python3 -m src.web.server
```

**Windows PowerShell**
```powershell
python --version
$env:PYTHONUTF8 = "1"
python -m src.web.server
```

**Windows CMD**
```bat
python --version
set PYTHONUTF8=1
python -m src.web.server
```

打开[本地工作台](http://127.0.0.1:8080)，选择 Mock，输入“离线对比 KRAS 近三年全球与中国参与、文献摘要、竞争格局和授权交易”，确认计划并执行。交付快照应返回 69 项登记，其中 23 项列出中国中心。完整退回、补查与归档流程见[案例说明](demo/README.md)。

服务首次运行时自动创建 `data/pharma.db`。端口占用时设置 `WEB_PORT`，需要隔离任务时设置 `PHARMA_DB_PATH`：
- macOS / Linux：`WEB_PORT=8081 python3 -m src.web.server`
- Windows PowerShell：`$env:WEB_PORT=8081; python -m src.web.server`

> 角色切换仅供可信单机演示，未集成企业账号认证。

### 配置自己的模型

**只体验审批流程**可直接使用 Mock 和随仓库提供的样例，无需密钥或自备数据库。要用真实模型，在下载并解压后的项目根目录执行 `cp .env.example .env`（Windows PowerShell 用 `Copy-Item .env.example .env`）。已有 `.env` 时直接编辑。下方示例请替换同名配置，密钥只填在自己的 `.env` 中，切勿提交。 修改后重启工作台，页面中的模型选择也要与配置一致。

**云端 DeepSeek**　用自己的账号在服务商控制台创建密钥，填入以下配置，页面选择 DeepSeek。

```dotenv
LLM_PROVIDER=deepseek
DEEPSEEK_API_KEY=替换为你的DeepSeek密钥
DEEPSEEK_MODEL=deepseek-chat
```

其他 OpenAI 兼容服务可设 `LLM_PROVIDER=openai`，填入自己的 `OPENAI_BASE_URL`、`OPENAI_MODEL` 和 `OPENAI_API_KEY`。

**本机 Ollama**　在运行项目的电脑上安装 [Ollama](https://ollama.com/download) 并启动应用。命令行安装可用 `ollama serve` 启动，服务已运行时跳过。另开终端执行以下命令。

```sh
ollama list
# 已有合适模型可跳过下载
ollama pull qwen3-vl:8b-instruct
curl http://127.0.0.1:11434/api/tags
```

把下面的示例模型名换成你在 `ollama list` 中看到的完整名称（含标签）。

```dotenv
LLM_PROVIDER=ollama
OLLAMA_BASE_URL=http://127.0.0.1:11434
OLLAMA_MODEL=qwen3-vl:8b-instruct
LLM_TIMEOUT_SECONDS=180
```

页面选择 Ollama，无需密钥。这里使用原生接口，程序会自动追加 `/api/chat`，地址末尾不要加 `/v1`。若只想用本地模型，避免选择 Auto，它会优先尝试可用的云端模型。实时检索临床和文献数据仍会联网。

**验证模型**　在项目根目录运行以下命令，检查实际返回的模型标识。若显示 `mock_fallback`，说明系统回退到了模板生成，请检查服务地址、模型名和超时设置。

```sh
python3 -c 'from src.llm_client import LLMClient; print(LLMClient().chat("只回复 OK", "测试")[1])'
```

**用 Docker 连接自己电脑上的 Ollama**　先按上面填写 .env，再运行以下命令。云端模式可去掉 `--add-host` 及 `-e OLLAMA_BASE_URL=...`，保留 `--env-file .env`。

```sh
docker build -t pharmainsight .
docker run --rm --env-file .env --add-host=host.docker.internal:host-gateway -e OLLAMA_BASE_URL=http://host.docker.internal:11434 -p 127.0.0.1:8080:8080 pharmainsight
```

容器内的 `host.docker.internal` 指向运行 Docker 的电脑。直接用 Python 在本机运行时改用 `127.0.0.1`。若模型在另一台机器，换成你有权访问的服务地址和端口。Linux 上若宿主机能访问但容器连接失败，请检查 Ollama 的监听地址及防火墙，仅允许受信任的网络访问，避免将 11434 端口暴露到公网。 上述容器删除后不会保留任务历史。

### 其他入口

```bash
# 命令行（CLI）提问（Windows 将 python3 改为 python）
python3 -m src.cli --provider mock --session example -q "离线 KRAS 近三年中国参与与授权交易"
python3 -m src.cli --provider mock --session example -q "只看 II 期和 III 期"
```

可选的 Docker 部署方式为 `docker build -t pharmainsight .`，再执行 `docker run --rm -p 127.0.0.1:8080:8080 pharmainsight`（跨平台统一环境，不依赖宿主机系统）。仅限可信单机环境，没有账号认证；未挂载卷时容器删除后不保留本次历史。

## 开发环境与依赖说明

- **开发与实测环境**：本次验证使用 macOS（Apple Silicon）、Python 3.12 和内置状态机。Dockerfile 使用 `python:3.12-slim`。
- **跨平台兼容性**：核心代码仅使用 Python 3.10+ 标准库（`sqlite3`、`http.server`、`urllib`、`pathlib` 等），提供 Windows 启动命令，本次未在 Windows 主机实测。

| 使用场景 | 环境及配置 |
|---|---|
| 默认工作台、CLI、MCP、离线测试 | Python 3.10+，推荐 3.12，使用标准库（含 sqlite3）。从源码运行无需 `pip install` 第三方依赖 |
| 实时临床和文献检索 | 需要访问 ClinicalTrials.gov 和 Europe PMC。默认离线主题为非小细胞肺癌的 HER2、EGFR、KRAS。其他组合可能自动联网 |
| 在线生成或本地模型 | 可选 DeepSeek、DashScope、OpenAI 兼容服务或 Ollama。按 [.env.example](.env.example) 复制为 `.env` 配置后重启。选用外部服务会发送问题与选中的证据，可能计费 |
| 可选评测绘图 | 仅重新生成总览图时需要 Matplotlib、NumPy 和中文字体，见[评测说明](evals/README.md) |
| 可选开发工具 | [pyproject.toml](pyproject.toml) 声明 pytest 开发依赖。默认使用内置状态机，环境安装兼容 `langgraph` 时自动切换为官方 `StateGraph` |
| 容器部署 | 可选 Docker（Windows/macOS/Linux 通用），镜像使用 Python 3.12，录屏和报告附件无需复制到运行镜像 |

模型与数据源独立配置。要完全离线复现，请选 Mock，并在问题中注明“离线”，使用内置 NSCLC 主题。研究窗口固定为 2021—2025 年，近三年指 2023—2025 年。临床和文献可按需联网，离线文献仅有题录。SEC 数据由脚本单独更新，拜耳管线与授权条款使用公开原文的人工摘录。企业核查限单靶点 NSCLC，交易样例限 KRAS 再鼎与 Mirati 的一笔授权。

## 架构说明

系统将一次医药信息洞察拆分为 **4 个清晰阶段**，核心原则是“**先查证、再汇总、最后人工把关**”（规则解析意图，模型仅参与起草研究假设或核查问题，不直接执行任意 SQL，也不代替人工做审批决策）：

1. **意图识别与任务规划**（[intent.py](src/agents/intent.py)、[skills.py](src/agents/skills.py)）：先从用户提问中提取时间范围、适应症、地区及企业核查意图，再从 12 个预置技能（Skills）中组合出本次要执行的任务清单。
2. **双源取证与交叉核对**（[research.py](src/tools/research.py)、[abstracts.py](src/tools/abstracts.py)）：每次调研按范围获取两类证据—— **临床试验结构化数据（SQLite 只读聚合）** 与 **医学文献（Europe PMC 摘要或题录混合检索）**，并核对样本量与分组总数是否一致；若涉及企业管线、财务或授权合作（BD）问题，还会额外关联申报记录、财务数据与年报条款。
3. **防幻觉分流与草稿生成**（[research.py](src/agents/research.py)）：
   - 查不到有效样本时，**拒答或提示放宽检索条件**；
   - 数据核对通过后，生成带句级引用的统计简报草稿（支持配置不同大模型，离线时使用 Mock 模式）。
4. **人工审核闭环（HITL）**：草稿经引用检查后由**分析师提交 → 负责人审核**；审核通过则归档进入正式报告库，若被退回则基于原版本补充检索并重新走规划流程。

![研发调研与人工审核流程](demo/diagrams/research-workflow.png)

[编辑源文件（draw.io）](demo/diagrams/research-workflow.drawio)

- **核心复用**：[研究工作流](src/agents/research.py) 复用了统一的状态机、执行轨迹追踪、多模型适配与持久化能力；[前端界面](src/web/static/index.html) 提供趋势、管线、文献与报告的交互展示；MCP 服务对外暴露 `research_trends` 工具。

## 项目目录

| 位置 | 内容 |
|---|---|
| [src/](src/) | 工作流、技能、检索、模型适配、Web、CLI、MCP 及数据采集代码 |
| [data/](data/README.md) | 公开快照、数据来源、统计口径与刷新说明。采集程序位于 [src/data_pipeline/](src/data_pipeline/) |
| [tests/](tests/README.md) | 自动化测试及按模块排查方法 |
| [evals/](evals/README.md) | 评测题库、运行脚本、验证结果与失败案例 |
| [demo/](demo/README.md) | KRAS 业务场景、视频章节、操作步骤及正式报告 |

## Agent 评测验证

```bash
python3 -m unittest discover -s tests -q
python3 -m evals.run_eval
```

查看[逐题评测结果](evals/results/eval_summary.md)。
端到端案例可用 `python3 -m evals.report_replay` 在独立临时数据库中复现。
