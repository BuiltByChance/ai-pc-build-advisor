# AI 电脑装机与智能升级决策平台 V3.1

基于教师的 `clothing-service-gsd2401` 智能客服教学工程改造，使用 Python、LangChain、LangGraph、Chroma、SQLite 和 Streamlit 实现装机推荐、旧机诊断及升级决策平台。

**公开仓库** [BuiltByChance/ai-pc-build-advisor](https://github.com/BuiltByChance/ai-pc-build-advisor)。V1.0、V2.0、V2.0.1、V2.1、V3.0 均保留对应 Git 标签。V3.1 基于 `v3.0.0` 继续迭代。

**首次体验**：[下载最新版 ZIP](https://github.com/BuiltByChance/ai-pc-build-advisor/archive/refs/heads/main.zip)，解压后按 [部署与一键运行](#部署与一键运行) 的步骤启动。无需 API 密钥即可使用本地规则演示，配置自己的密钥后可体验真实 Agent 和语义检索。

## V3.1 RAG 知识库扩充

- 31 篇中文硬件知识文档、93 个按主题切分的可追溯知识块。补充 AMD/Intel 平台、内存套条与 XMP/EXPO、SSD、ATX 3.1 电源线材、光追与帧生成、跑分解读、专业软件、故障排查和核显办公等内容。
- 每个内置知识块附资料依据，包括硬件厂商、软件官方手册、Blender Open Data 和项目数据/规则说明。检索时将文献链接保存在引用元数据中，网页可直接查看来源。
- 内置 Markdown 变更会自动更新知识库修订，使用真实语义模式根据内容建立新的本地 Chroma collection。真实语义模式调用阿里云 `text-embedding-v4` 服务，需向该 API 发送待向量化的文档段落和查询。选择本地 n-gram 模式时，Embedding 运算在本机完成。
- 使用固定 60 道问题比较同一检索配置下的优化前后表现，包含原始 30 道和新扩展 30 道。完整实测报告见 [RAG 检索对比](data/rag_evaluation_comparison.json)。

## V3.1 LLM 候选方案重排序

- 推荐算法先过滤预算、兼容性、锁定配件和强制约束，再为性能优先、均衡、性价比优先分别保留算法默认方案和至多三套得分接近的独立候选。
- 在真实 Agent 模式中，配置推荐工具额外调用当前聊天模型，提供每组候选的实际价目、完整配件名称、相对性能指标及用户需求。模型使用结构化输出返回各组候选的完整 ID 排列；服务端选取第一位完整方案，校验排名集合、金额、目录修订及最终兼容性。
- 工作台的“LLM 候选选择记录”展示当前策略的候选、算法评分、模型排名、默认方案和最终入选方案。模型调用进入现有 Agent 监控统计，模型不可用、排名无效或只有默认候选时使用算法方案。离线模式、用户确认的手工编辑和定向换件保留原有确定性流程。
- 模型参与用户偏好的定性取舍，其排序使用目录价格、相对评分、可获得的真实 Blender 渲染跑分和带测试条件的游戏测量。价格为带日期的参考报价，需结合实际购买信息核对。

## V3.1 对话内动态调整

- 在同一会话直接输入“再加 1000 元”“预算减少 500 元”，系统以已保存的新购总预算为基数计算绝对金额，再调用实际预算、推荐和兼容性工具。无法确定基数或金额超出允许范围时，请求澄清。
- 输入“显卡换贵一点，其他尽量保留”“只换更便宜的固态，其他不变”，从最新方案（优先使用当前网页选择的策略）挑选严格符合参考价方向的同类型号。也可明确指定性能优先、均衡或性价比优先方案。
- 新定向调整 LangChain 工具优先保留其他组件；需要联动时按其他配件变更数从少到多搜索，遵守已有配件锁定、预算及强制约束。明确要求其他不变时仅接受单件替换。没有可行方案时保留历史配置；达到搜索数量上限会注明。
- 相对预算变更与定向调整可以合并，如“总预算加 1000 元，显卡换贵一点”。定向方案提供真实单件价差、整机支出、保留件数、性能相对指数变化及联动明细，可以重新对比、导出。

## V3.1 界面更新

新版采用黑白灰浅色界面，装机咨询首页集中显示输入和快捷咨询；生成方案后显示会话与配置双栏，支持方案切换、直接导出和展开本轮 AI 执行记录。侧栏分为五个工作区域：

- 装机工作台：咨询、记忆、配置清单、Agent 实时调用记录、Excel/PDF。
- 方案与升级：方案对比、配置编辑器、旧机升级约束、整机诊断、方案历史。
- 硬件查询：装机推荐库、真实市场目录、详细规格和单品对比。
- AI 技术展示：LangGraph 工作流、RAG 检索与评估、Agent 监控。
- 数据管理：硬件价格和知识库文档。

导航使用独立页面视图；会话 ID、已保存画像及方案在切换页面时保持一致。 在侧栏选择历史会话后，可点击“删除当前会话”并确认，清理关联对话、配置历史、需求记忆和 Agent 检查点。原有 V3.1 后端及硬件数据快照继续使用。

## V3.1 硬件数据更新（2026-W51）

- 最新装机推荐库含 739 款有来源的硬件，包含 679 个扩展条目及 60 个早期有公开价格来源的型号。淘汰 66 个课程参考型号，清理其模拟价格历史，并从默认推荐和查询中排除。历史部署中的已登记旧配件仍可用于旧会话留存。
- “硬件目录”页面提供 2,330 条真实市场 SKU 记录，支持按品牌、型号、类别查询，含 2,184 条最近记录有价的产品。另保存 9,480 条周度历史记录（其中 9,243 条带价格）和 126 条详细规格记录。
- 价格主要来自美国零售市场周末最低价，也包含少数厂商或单品零售列价，统一使用 2026-12-18 人民币中间价（1 USD = 6.7060 CNY）换算，列价及缺货状态有说明。
- 初次启动自动把数据快照写入 SQLite。推荐计算覆盖完整目录，在大目录中筛选兼顾价格、性能、插槽、供电和尺寸的代表候选。详见 [数据来源和字段说明](data/real_catalog/SOURCES.md)。
- 实际 Blender 渲染中位数与样本数单独展示，部分 GPU 附带实测游戏数据。游戏相对指数、主板负载界限及保守功耗属于模型参数。OpenDB 衍生数据适用 CC BY-NC-SA 4.0。

## V3.1 新增功能

| 模块 | 实现 |
|---|---|
| 多轮需求澄清 | LangGraph 在规划请求前识别缺失的预算、用途和已声明但未知的配件型号；SQLite 保存待补充状态和已知字段，补齐后恢复推荐。知识问答与导出等任务可独立进行。 |
| 回答事实与引用校验 | 工具型回答与实际结构化结果对齐；知识型回答检查本轮引用、具体型号、数值单位、型号/数值对应依据和典型兼容声明。发现问题时返回本轮检索原文。常规文字语义由模型生成，仍可通过引用查看依据。 |
| 交互式配置编辑器 | 枚举同类替代配件并检查当前价格、硬约束、锁定、完整兼容性与评分变化。用户预览、勾选确认并保存时再次核对目录修订、最新方案和画像，以事务生成新快照。 |
| Agent 监控 | 通过 LangChain `BaseCallbackHandler` 捕获实际模型请求、耗时、成功状态与服务端报告的 Token；同时聚合工具成功率、RAG 预检索耗时、校验修正和重算次数。自填每百万 Token 单价可估算费用。 |

### V3.1 操作示例

1. 输入“我想配一台电脑”，系统询问预算和用途。只回复“5000 元”，再回复“主要玩 CS2，已有 RTX 4060 显卡”，系统保存逐轮信息，自动继续推荐。已有明确预算和用途时直接处理，未指定分辨率使用当前画像默认目标。
2. 查看“LangGraph 工作流”和聊天右侧“事实与引用校验”，展开实际校验方法、问题、修正状态及引用。知识问答限定 Agent 为读取型工具，防止将知识检索误当成配置生成。
3. 选择“配置编辑器”，选中最新方案、配件类别和可行替代件。比较价差、性能指数和可用预算，勾选确认后保存新配置。旧方案快照保留，新的方案可直接下载 Excel/PDF。
4. 打开“AI 技术展示 → Agent 监控”，选择当前会话或本机历史，查看真实 Callback 用量与模型调用。无 Token 回传时用“未返回”表示，成本按操作者填入的单价和已知用量估算。

源码重点：`services/clarification.py`、`services/factcheck.py`、`services/configuration_editor.py`、`services/monitor.py`、`ui_v31.py`。数据库初始化会为已有 V3.0 运行数据补充监控字段与澄清表，历史记录仍可读取。

## V3.0 新增功能

| 模块 | 实现 |
|---|---|
| LangGraph 工作流 | `StateGraph` 读取画像、按请求路由、RAG 预检索、Agent 或诊断工具执行、逐套验证及至多一次条件重算。记录各节点状态、输入输出摘要和耗时，实时高亮路径并持久化历史状态图 |
| 整机瓶颈诊断 | `diagnose_pc` 工具对已知 CPU/GPU 参考指数、容量、电源余量和兼容性进行解释；完整旧机可按预算、可换清单计算兼容升级路径 |
| RAG 文档管理 | Markdown、TXT、文字型 PDF 上传，编辑、停用、删除上传文档、恢复内置文档。修订号使分块、关键词、向量检索及评估缓存随文档变化更新 |
| 硬件与价格管理 | 单品价格及来源日期维护、历史价格查询、Excel 批量更新及新增 SKU。整批校验并在 SQLite 事务中提交。已有型号规格保持稳定，历史配置使用原快照，新推荐使用当前目录 |

V3.0 在真实 LangChain Agent 的 12 个原有业务工具基础上增加 `diagnose_pc`，共 13 个工具。网页新增四个对应入口。

```mermaid
flowchart LR
    A[读取画像] --> B{路由任务}
    B --> |知识增强| C[RAG 检索]
    B --> |导出或对比| D[Agent / Tools]
    C --> D
    C --> E[整机诊断工具]
    D --> F{逐方案校验}
    E --> F
    F --> |通过或无方案| H[最终回复]
    F --> |失败且未重算| G[条件重算]
    G --> F
```

### V3.0 操作

1. 在“升级与约束”载入 2000 元旧机示例并生成推荐，查看“LangGraph 工作流”中的实际经过节点、耗时及验证结果。
2. 在“整机诊断”选择已有电脑或某个最新配置，选择目标分辨率、用途和升级预算，执行分析。也可在聊天输入“诊断我的电脑瓶颈和升级路径”。
3. 在“知识库管理”上传知识文件，编辑正文和启用状态，选择向量模式构建索引，再回到 RAG 检索页面验证新文档的引用。PDF 要求可提取文本，扫描件需要先 OCR。内置文档支持恢复原文。
4. 在“数据管理 → 硬件与价格”编辑单品参考价格和来源日期，查看记录。下载 Excel 模板修改价格或添加新 ID 后上传并提交。已有 ID 的型号及兼容性字段固定，新增 SKU 须填写完整规格。导入时全部校验，任一行失败会回滚整批更新。旧方案提示目录已变更，重新推荐后应用新版价格。

所有管理操作作用于本机运行时数据库。数据和用户知识文件不随源码发布。诊断采用教学参考指标和兼容规则，未使用实测 FPS；基准测试和实时市场接口属于未来扩展。

## V2.1 新增功能

| 模块 | 实现 |
|---|---|
| 旧机升级顾问 | 登记完整旧机，锁定必须保留的配件；可替换配件参与候选搜索，生成性能提升、长期升级、最小成本方案及前后相对指标变化 |
| 自定义约束 | 内存/SSD 最低容量、必须预留金额、CPU/GPU 限定品牌、DDR4/DDR5、机箱规格；软品牌偏好只增加排序分 |
| 硬件单品对比 | 支持自然语言或网页选择 2–4 款同类目录配件，查询价格、参数、相对指数及与已知配件的基础兼容结果 |
| 实时 Agent 工作台 | 咨询、配置方案、实时工具执行面板三栏布局，12 个真实 Tools，及时展示事件及结果 |
| RAG 评估 | 60 道人工标注问题，对关键词、向量、混合 RRF 计算 Top-4 命中率、召回率、精确率、MRR，并可检查每题来源 |
| 报告 | 原生 Excel、CSV 与可打印的 A4 中文 PDF，含总览、完整配件清单、每项规则与升级变更 |

当前 RAG 内置 31 篇硬件知识文档（93 个小节知识块），使用 `text-embedding-v4` 语义向量与中文关键词融合、Chroma、SQLite 检查点和历史会话功能。硬件推荐使用当前带来源的目录。

## 部署与一键运行

### Windows 一键启动（推荐）

1. 安装 [Python 3.12](https://www.python.org/downloads/)（64 位），安装时勾选 Add Python to PATH。
2. [下载最新版 ZIP](https://github.com/BuiltByChance/ai-pc-build-advisor/archive/refs/heads/main.zip)，完整解压到本地目录。已安装 Git 的用户也可执行 `git clone https://github.com/BuiltByChance/ai-pc-build-advisor.git`。
3. 双击项目根目录的 `启动装机顾问.bat`。脚本会自动生成 `.env` 配置模板、创建项目专用 `.venv`、安装依赖并启动浏览器。首次安装需要联网，可能需要几分钟。
4. 打开终端显示的 Local URL，通常为 `http://127.0.0.1:8501`。在装机工作台输入“5000 元预算，主要打游戏，偶尔剪视频”开始体验。

后续启动会复用本项目的虚拟环境，依赖清单更新时自动重新安装。关闭启动窗口或按 Ctrl+C 可停止服务。使用真实大模型时按下文填写 `.env`，随后重启应用。

### 手动部署（Windows）

在解压后的项目根目录打开 PowerShell，执行以下命令。

```powershell
py -3.12 -m venv .venv
if (!(Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1
```

如果仅有 `python` 命令，先运行 `python --version` 确认是 3.12，再使用 `python -m venv .venv`。

### 手动部署（macOS / Linux）

安装 Python 3.12、pip 和 venv 后，在项目根目录执行。

```bash
python3.12 -m venv .venv
test -f .env || cp .env.example .env
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m streamlit run app.py --server.address 127.0.0.1
```

应用首次运行会自动导入随仓库提供的硬件数据并初始化 SQLite，首次知识检索自动建立向量索引。可选地使用虚拟环境内的 Python 执行 `python -m rag.build_kb_index` 提前构建索引。运行数据保存在 `data/runtime/`，重启时仍会保留；迁移会话和知识库时，应在停止应用后备份整个运行目录。

### 大模型与 RAG 配置

一键启动会自动生成 `.env`。手动部署请复制 `.env.example` 为 `.env`，用文本编辑器打开并填写自己的阿里云百炼 API 密钥。也支持系统环境变量。默认自动使用 DashScope 或 DeepSeek 聊天模型。

```env
PROVIDER=dashscope
DASHSCOPE_API_KEY=填写自己的API密钥
DASHSCOPE_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
DASHSCOPE_MODEL=qwen-plus
EMBEDDING_MODE=auto
DASHSCOPE_EMB_MODEL=text-embedding-v4
```

`qwen-plus` 负责自然语言理解和 Agent 决策；`text-embedding-v4` 对文档和问题进行语义向量化。自动模式优先使用已配置的语义模型，接口不可用时明确降级为本地中文 n-gram 向量。本地规则演示无需外部 API，仍执行真实的 SQLite、RAG、推荐算法、价格与导出工具。仓库只包含密钥配置模板。

填写密钥后保存并重启应用，在侧栏“模型与运行模式”中确认已检测到模型，选择真实 Agent 模式。请使用自己的 API Key，模型调用费用由密钥所属账户承担。`.env` 已被 Git 忽略，请勿将密钥发给其他人或提交到仓库。

### 局域网访问与常见问题

若要让同一局域网内的设备访问，在 Windows PowerShell 中使用以下命令启动（macOS / Linux 将 Python 路径替换为 `.venv/bin/python`）。

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 0.0.0.0 --server.port 8501
```

其他设备可访问 `http://本机局域网IP:8501`。Windows 可使用 `ipconfig` 查询地址，并按需允许私有网络防火墙访问 TCP 8501。当前应用按单机、课堂演示设计，所有访问者共用运行数据库和管理页面；互联网公开部署前需要实现登录、会话隔离和服务端密钥管理。

| 问题 | 处理方法 |
|---|---|
| 提示 Python 3.12 未找到 | 安装 Python 3.12 后重新打开启动脚本，或使用上面的手动部署命令。 |
| 首次依赖下载失败 | 检查网络、PyPI 访问情况后重试，安装失败时脚本会显示具体错误。 |
| 浏览器没有自动打开 | 手动访问命令行中的 Local URL。 |
| 8501 端口已被占用 | 按 Ctrl+C 关闭旧服务，或在手动启动命令后追加 `--server.port 8502`。 |
| 真实 Agent 不可用 | 检查 `.env`、API Key、账户余额及模型权限，保存后重启；也可选择本地规则模式。 |
| PDF 中文缺字 | 配置 `PC_ADVISOR_PDF_FONT` 指向支持中文的可嵌入 TrueType 字体。 |

## 使用方式

1. **新装机**：输入“5000 元预算，主要打游戏，内存至少 32GB，SSD 至少 1TB，预留 500 元”，或在“升级与约束”标签手动设置。算法在强制约束内搜索，软品牌偏好仅影响排序。
2. **旧机升级**：打开“升级与约束”，点“载入 2000 元旧机升级示例”，可直接保存并生成三套升级建议。已有完整目录型号须登记，允许更换的型号勾选，其余型号保持锁定。未知旧配件需要补齐信息。
3. **单品对比**：打开“硬件单品对比”选配件类型和型号，或直接问“RTX 4060 和 RX 7600 对比哪个好？”。已有系统信息足够时，工具也会检查基础兼容。
4. **检索评估**：在“RAG 知识库与评估”选择本地或真实语义 Embedding，运行 60 题评估，查看三种方法的真实指标和单题引用，也可查看内置版本的优化前后对比。
5. **报告下载**：工作台可下载全部或单套 Excel/PDF，历史方案也支持下载。Windows 默认尝试嵌入系统雅黑字体；可通过 `PC_ADVISOR_PDF_FONT` 指定可嵌入 TrueType CJK 字体。

## 源码与课程讲解

| 模块 | 文件 |
|---|---|
| 模型 Model I/O、提示词 | `config/llm_factory.py`、`config/constants.py` |
| 结构化画像、强制约束与偏好 | `config/schemas.py`、`services/requirements.py`、`services/constraints.py` |
| 候选组合、Pareto 筛选、升级收益 | `services/recommendation.py` |
| LLM 候选重排序与结果校验 | `services/recommendation_rerank.py` |
| 价格与兼容性 | `services/hardware_service.py` |
| 硬件单品对比 | `services/hardware_compare.py` |
| LangChain Tools | `tools/hardware_tools.py`（13 个工具） |
| Agent、持久化检查点 | `stages/v6_agent.py`（`create_agent`、`SqliteSaver`） |
| LangGraph 条件工作流 | `services/workflow.py`（`StateGraph`、conditional edges、实际节点事件） |
| 整机瓶颈诊断 | `services/diagnosis.py` |
| 知识文档和硬件管理 | `services/knowledge_admin.py`、`services/catalog_admin.py` |
| 本地规则与业务保障 | `stages/offline_demo.py`、`services/advisor.py` |
| RAG 知识库构建及混合检索 | `rag/build_kb_index.py`、`services/rag_service.py` |
| 检索评价 | `services/rag_evaluation.py`、`data/rag_evaluation.json` |
| SQLite 画像、对话与方案 | `services/database.py` |
| Excel、PDF 报告 | `services/export_service.py`、`services/pdf_report.py` |
| 双栏网页工作台与分组导航 | `app.py`、`ui_v3.py` |

### 推荐及升级算法

1. 通过大模型工具或界面保存结构化需求与固定配件约束，明确需求先入库避免模型并发工具读取旧状态。
2. 强制约束和预留预算用于过滤合格组合；已有固定配件不允许被替换，若固定配件与硬约束冲突，将返回对应冲突。
3. 在升级模式下比较完整原机与新候选，保留配件新购成本为 0，替换配件只计算新购成本。若旧机配件信息不足或没有任何获准替换的型号，先要求补齐或明确范围。
4. 核心组合经插槽、内存、主板供电、功耗、机箱和散热筛选；支撑配件保留价格/升级能力 Pareto 前沿。分别按当前需求的相对游戏/创作收益、长期平衡、最小升级支出排序。
5. 价格与兼容性由确定性工具计算。配置快照持久保存基线、替换清单、保留清单与相对指标差分，与网页及导出报告使用同一份数据。

## 回归与检索评估

```powershell
python -m scripts.smoke_test
python -m scripts.v21_test
python -m scripts.v3_test
python -m scripts.v31_test
python -m scripts.consultation_intent_test
python -m scripts.rerank_test
python -m scripts.v31_live_test
python -m scripts.evaluate_rag --mode local
python -m scripts.evaluate_rag --mode dashscope
python -m scripts.compare_rag --mode dashscope
python -m scripts.live_test
```

离线测试在独立临时数据库验证 V2/V2.1/V3 回归及 V3.1 多轮澄清、事实与引用校验、替换预览和确认、过期价格拦截、实际 Excel/PDF 与监控聚合。`v31_live_test` 验证真实 Agent、Callback Token 和知识问答路由。云端评估与 Live Test 需要真实 API 密钥。

本次真实语义向量实测使用同一套 60 道人工标注问题和 Top-4 知识块按唯一来源统计，参考基线提交 `9212a22`。

| 方法 | 命中率 | 召回率 | 精确率 | MRR |
|---|---:|---:|---:|---:|
| 关键词 | 100% | 90.28% | 45.56% | 0.9139 |
| text-embedding-v4 向量 | 100% | 90.56% | 46.81% | 0.9750 |
| 混合 RRF | 100% | 91.94% | 48.61% | 0.9667 |

混合检索总体命中率从 65% 提升至 100%，召回率从 51.11% 提升至 91.94%。扩展题的新主题在旧库中缺少对应文档，改善包含知识覆盖度增加的影响。原 30 题的混合召回率仍为 87.22%，MRR 从 1.00 变为 0.95。详细单题数据和两组分开统计见 [实际评估报告](data/rag_evaluation_comparison.json)。

`scripts.compare_rag` 通过 Git 历史读取基线知识库，复现实验时需使用含基线提交的 Git 克隆目录；直接下载 ZIP 可通过 `scripts.evaluate_rag` 评估当前知识库，并查看仓库自带的前后对比报告。

所有版本目录的 `data/runtime/` 独立，包含 `advisor.db`、Agent 检查点和 Chroma 索引。Git 忽略运行时数据、虚拟环境、个人 `.env` 和生成报告。**扩展目录价格、规格和测量均附来源依据，供电上限及相对性能指数包含模型估计**。实际购买需核对具体 SKU、厂商兼容列表、功耗、尺寸、实时价格及基准测试条件。

现场演示参考《答辩演示指南》。
