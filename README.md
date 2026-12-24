# AI 电脑装机顾问 V2.0

基于教师的 `clothing-service-gsd2401` 智能客服教学工程改造，使用 Python、LangChain、Chroma、SQLite 和 Streamlit 实现可解释的智能装机推荐系统。

**公开仓库** [BuiltByChance/ai-pc-build-advisor](https://github.com/BuiltByChance/ai-pc-build-advisor)。V1.0 在 `v1.0.0` 标签保留，V2.0 使用 `v2.0.0` 及后续补丁标签（当前 `v2.0.1`）。

## 版本亮点

| 模块 | V2.0 |
|---|---|
| 多目标推荐 | 75 款课程参考硬件；支持 1080P / 2K / 4K、电竞、游戏、创作和办公需求；预算内兼容候选与 Pareto 支撑配件前沿 |
| 解决过配 | 对受 CPU/GPU 限制的有效游戏指数评分，目标容量与升级空间量化；已有配件成本计零 |
| RAG | 15 篇文档、30 个小节知识块；`text-embedding-v4` 语义向量 + 中文 n-gram 关键词排序 + RRF 融合 |
| Agent | 9 个 LangChain 工具，真实执行事件、输入参数、返回结果、耗时和来源，补充必要的服务端校验 |
| 持久化 | 预算、用途、分辨率、游戏、已有硬件、对话、工具事件与配置快照 |
| 网页 | 实时工具流程、聊天自动滚动、预算条、方案对比图、知识来源浏览、硬件目录与历史 |
| 导出 | 原生 `.xlsx` 工作簿，含方案总览、价格、兼容报告及图表；支持单套 Excel/CSV、全部与历史方案 Excel |

## 一键运行

在 Windows 双击 `启动装机顾问.bat`。建议安装 Python 3.12；脚本会优先复用可用环境，缺依赖时自动安装。浏览器地址以终端 Local URL 为准。

也可以在项目根目录运行：

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m streamlit run app.py
```

首次运行会初始化硬件目录和会话数据库。知识库索引会在第一次检索时创建；希望提前构建时，使用所安装的 Python 运行 `python -m rag.build_kb_index`。

### 模型配置

默认 `PROVIDER=auto`，读取系统环境变量中的 `DASHSCOPE_API_KEY` 或 `DEEPSEEK_API_KEY`。将 `.env.example` 复制为 `.env`，使用自己的模型配置：

```env
PROVIDER=dashscope
DASHSCOPE_API_KEY=填写自己的API密钥
DASHSCOPE_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
DASHSCOPE_MODEL=qwen-plus
EMBEDDING_MODE=auto
DASHSCOPE_EMB_MODEL=text-embedding-v4
```

`qwen-plus` 负责自然语言理解及自主工具调用；`text-embedding-v4` 是文本向量化模型，负责将问题和资料映射到语义向量空间。`EMBEDDING_MODE=auto` 有 DashScope 密钥时优先调用语义模型，无密钥或接口不可用时使用本地中文 n-gram 哈希向量，检索结果注明实际方式及降级状态。也可手动设置 `local` 或 `dashscope`。本地规则演示总是使用本地向量，无需模型 API。

也支持 DeepSeek、Ollama 和 OpenAI 兼容聊天模型。真实 Agent 模式要求模型支持 Tools；模型不可用时可切换到明确标注的本地规则演示。项目不包含 API 密钥。

## 功能入口

- 装机工作台：自然语言咨询、实时工具执行流程、配置清单、相对指标、预算利用率和兼容性报告。
- 方案对比：三套配置的预算、游戏/创作/升级/需求指数、支出分布、前后配置价格变化。
- RAG 知识库：检索问题、查看向量及关键词排名、引用 ID、小节和原文。
- 硬件目录：按类别、型号、价格过滤 75 款课程参考配件。
- 方案历史：保存每次推荐的快照并下载 Excel。用户画像可修改预算、分辨率、用途、游戏和已有配件。

## 系统结构和课程组件

```text
app.py                       Streamlit 交互 / 实时工具进度
config/                      ChatOpenAI / Embeddings / Prompt / Pydantic
services/database.py          SQLite 用户画像、消息、配置快照
services/requirements.py      结构化需求识别和目标映射
services/recommendation.py    多目标评分、Pareto 前沿及固定配件搜索
services/hardware_service.py  价格与基础兼容性规则
services/export_service.py    openpyxl 原生 Excel 工作簿
rag/build_kb_index.py        Document、Markdown 分节与文本切分
services/rag_service.py       Chroma + 关键词融合及可追溯引用
stages/v5_rag.py             可单独演示的传统 RAG Chain
stages/v6_agent.py           create_agent + SqliteSaver
stages/offline_demo.py       明确标记的本地规则演示
tools/hardware_tools.py      LangChain @tool 及实际事件记录
services/advisor.py           统一回复入口与明确的异常降级
data/hardware.csv            75 款课堂目录参数和价格
data/kb/                     15 篇知识文档
scripts/smoke_test.py         临时目录本地回归测试
scripts/live_test.py          可选真实 API 验证
```

| 老师教学知识点 | V2 实现位置 |
|---|---|
| Model I/O、Prompt | `config/llm_factory.py`、`config/constants.py` |
| Structured Output / 参数校验 | `config/schemas.py`、`services/requirements.py` |
| RAG | `rag/build_kb_index.py`、`services/rag_service.py` |
| LangChain Tools | `tools/hardware_tools.py` |
| Agent 自主工具调用 | `stages/v6_agent.py` 的 `create_agent()` |
| 持久化 Memory | `SqliteSaver` 与 `thread_id`，`services/database.py` |
| Chain | `stages/v5_rag.py` 的 Runnable 与 Prompt 链 |

## 推荐器原理

1. 把自然语言明确出现的预算、分辨率、游戏、工作负载、已有配件映射到需求画像。未明确修改的字段继续保留。
2. 固定已有配件，按 CPU、GPU、内存及 SSD 核心组合枚举。对满足插槽、供电、机箱及散热的主板、电源、机箱、散热支撑组合做价格/升级能力 Pareto 筛选，排除更贵且无评分收益的组合。
3. 根据场景设置 CPU/GPU 相对权重与目标内存/SSD 容量。游戏指数考虑双方性能限制与过配惩罚；创作指数、升级指数及需求匹配量化不同的取舍。
4. 筛掉超预算组合；游戏优先、均衡、性价比分别排序；价值方案设相对需求下限；结果完成最终规则复核，避免重复组合。
5. 确定性 Python 工具计算价格，已有配件的新购支出为 0。输出候选统计、评分、配件支出分布和未达到需求目标的提示。

这些评分为课程内部相对指标（0–100）。性价比为每千元综合相对指数；目标匹配度是规则评分，均非游戏实测 FPS 或实际渲染速度。课堂目录为 2026-12-24 参考样本，价格、尺寸、供电参数及主板演示负载上限属于课程数据。购买前需核实厂商 CPU 支持表、BIOS、具体 SKU、实际功耗与安装空间。

## Agent 与 RAG

网页主流程使用 LangChain `create_agent`。大模型可自主选择 9 个实际工具：读取用户画像、更新画像、查询硬件、搜索知识库、生成方案、计算价格、兼容性检测、前后对比、导出 Excel/CSV。明确的用户需求先通过工具写入业务画像，防止模型并发工具调用读取上一轮状态。必要的确定性检查由服务端补齐，且与 Agent 自主调用分别标记。实时界面显示每个工具的开始/完成状态，历史记录保留输入、结果、耗时、调用来源。

知识文档按 Markdown 标题切分，每块有稳定引用 ID、来源文件和小节。Chroma 召回向量候选，本地关键词按中文双字词、词频和逆文档频率排名，以 RRF 融合排序返回最多四个来源片段。向量库按文档内容及模型版本建立集合，同一查询可缓存。编辑 KB 文档后重启应用可建立新版本。

业务 SQLite 文件保存在 `data/runtime/advisor.db`，包含 `hardware`、`sessions`、`messages`、`builds`。LangGraph 检查点和 Chroma 索引也保存在 `data/runtime/`。应用启动不会清空会话。V1 和 V2 分别在各自目录运行，本地数据独立。运行时数据、`.env`、虚拟环境均排除在 Git 仓库之外。

## 测试

```powershell
python -m scripts.smoke_test
```

默认自检无需外部 API，在独立临时目录内测试 75 款目录、15 篇 RAG、语义目标映射、三类策略差异、预算筛选、跨 Python 进程记忆、已有硬件零成本、兼容性冲突、事件流、Excel 数据、历史对比及会话隔离。

配置自己的 DashScope API 密钥后可执行真实模型集成测试：

```powershell
python -m scripts.live_test
```

现场演示请参考《答辩演示指南》。
