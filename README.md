# AI 电脑装机顾问

**课程项目名称：基于 LangChain 与 RAG 的 AI 智能电脑装机推荐系统**

基于教师提供的 `clothing-service-gsd2401` 智能服装客服教学项目改造。项目保留教师示例中的配置工厂、LangChain Agent、工具函数、RAG 检索与服务分层，将业务逻辑改造成电脑装机推荐、硬件价格计算和兼容性检测。网页由 Streamlit 实现。

## 1. 启动方式

Windows 用户可在项目目录双击 `启动装机顾问.bat`。本机已经准备好 Python 3.12 环境；移动到其他电脑后，该脚本会在安装了 Python 3.12 的情况下创建 `.venv` 并安装依赖。启动后浏览器打开网页，访问地址以终端显示的 Local URL 为准（通常为 `http://localhost:8501`）。

也可以通过终端启动（项目根目录）：

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m streamlit run app.py
```

首次运行会自动初始化硬件和会话数据库。首次知识检索会从 Markdown 文档构建 Chroma 索引。也可以提前执行：

```powershell
python -m scripts.create_demo_db
python -m rag.build_kb_index
```

以上命令中的 `python` 应为安装项目依赖的解释器。

### 大模型配置

项目支持 DashScope、DeepSeek、Ollama 与 OpenAI 兼容接口。默认自动检测系统环境变量 `DASHSCOPE_API_KEY` 或 `DEEPSEEK_API_KEY`。如需手动配置，复制 `.env.example` 为 `.env`，填写自己的密钥、模型和 API 基础地址。

```env
PROVIDER=dashscope
DASHSCOPE_API_KEY=填写自己的API密钥
DASHSCOPE_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
DASHSCOPE_MODEL=qwen-plus
```

应选择支持工具调用的聊天模型。网页侧边栏可切换真实大模型 Agent 与本地规则演示。真实 Agent 决策使用配置的模型 API；规则演示无需 API，依然执行真实 RAG、数据库查询、计算与兼容性函数。界面会标注每次回复实际采用的模式。API 连接失败时可以切换演示模式再试。

默认本地 RAG 使用 LangChain `Embeddings` 接口实现的中文 n-gram 哈希向量，Chroma 做向量相似度查询，不需要另外的嵌入模型密钥。也可设置 `EMBEDDING_MODE=dashscope` 使用配置的云端嵌入模型，索引按文档内容与向量模型配置版本创建。

## 2. 功能入口

- 装机工作台：自然语言需求、配置推荐、实际工具调用记录、三套方案价格和兼容性报告、CSV 下载。
- 历史会话：不同会话独立保存，同一会话从 SQLite 读取预算、用途、已有配件和历史聊天。
- 编辑用户画像：手工补充、修改预算和已有配件，再在对话中要求重新生成方案。
- 硬件目录：52 款演示硬件，支持按配件分类与型号检索。
- 方案历史：保留每次生成的配置清单、金额、兼容状态和下载入口。

## 3. 源码结构与教师代码的对应关系

```text
pc-build-advisor/
├─ app.py                      Streamlit 网页
├─ run.py                      命令行入口（延续教师 run.py）
├─ config/
│  ├─ settings.py              配置 / SQLite 路径
│  ├─ llm_factory.py           ChatOpenAI + Embeddings 工厂
│  ├─ constants.py             装机 Agent 系统提示词
│  └─ schemas.py               Pydantic 持久化画像参数
├─ stages/
│  ├─ v3_memory.py             持久会话历史入口
│  ├─ v5_rag.py                可单独演示的 RAG 链
│  ├─ v6_agent.py              create_agent + SqliteSaver
│  └─ offline_demo.py          本地规则演示与配置摘要格式化
├─ tools/hardware_tools.py     7 个 LangChain @tool
├─ services/
│  ├─ advisor.py               统一会话及回复入口
│  ├─ database.py              SQLite 持久化
│  ├─ hardware_service.py      查询、价格、兼容性、优化与导出
│  └─ rag_service.py           Chroma Retriever
├─ rag/
│  ├─ build_kb_index.py        文档加载、文本切分与索引构建
│  └─ local_embeddings.py      本地中文向量接口
├─ data/
│  ├─ hardware.csv             教学参考硬件参数与价格
│  └─ kb/                     6 篇 Markdown 硬件知识
└─ scripts/
   ├─ create_demo_db.py        数据库初始化
   └─ smoke_test.py            端到端的本地集成验证
```

| 课程知识点 | 实现位置 | 说明 |
|---|---|---|
| Model I/O | `config/llm_factory.py` | `ChatOpenAI` 封装统一模型接口 |
| Prompt | `config/constants.py`、`stages/v5_rag.py` | Agent 系统约束、`ChatPromptTemplate` |
| Structured Data | `config/schemas.py` | Pydantic 校验预算与已有配件参数 |
| Tools | `tools/hardware_tools.py` | 用 `@tool` 封装确定性 Python 函数 |
| RAG | `rag/build_kb_index.py`、`services/rag_service.py` | `Document`、`RecursiveCharacterTextSplitter`、`Embeddings`、`Chroma`、`as_retriever` |
| Chain | `stages/v5_rag.py` | `RunnablePassthrough`、`RunnableLambda`、`StrOutputParser` |
| Agent | `stages/v6_agent.py` | `create_agent` 自主选择并执行工具 |
| Memory | `stages/v6_agent.py`、`services/database.py` | `SqliteSaver` + `thread_id` 检查点、持久业务画像和聊天记录 |

网页的实际主流程采用 V6 Agent，RAG 作为工具接入。V5 文件可独立演示传统 RAG 链。老师原项目 V6 使用 `InMemorySaver`，本项目改为 `SqliteSaver`，同时保存结构化用户画像。价格清单与推荐摘要由工具返回的同一份数据生成，防止模型复述时产生不一致。模型漏掉确定性的必要检查时，服务端补充执行并在调用记录注明来源。

## 4. 实现原理

1. 用户输入自然语言，应用读取当前会话画像并传给 Agent。
2. 大模型根据任务自主调用 `update_profile`、`search_hardware_knowledge`、`query_hardware` 等工具。
3. `recommend_builds` 从 SQLite 读取硬件目录，按固定已有配件、预算、基础兼容性筛选组合，按照三种目标函数排序并保存结果。
4. `calculate_price` 汇总新购金额，已有硬件价格计零；`check_compatibility` 实际计算插槽、DDR、功耗、接头、风冷、板型和尺寸等规则。
5. 方案、工具调用、来源片段、聊天及画像保存到 SQLite。Streamlit 展示方案，并使用 `export_csv` 生成带 UTF-8 BOM 的 CSV，可由 Excel 打开。

### 数据设计

业务数据库位于 `data/runtime/advisor.db`，包括 `hardware`（硬件）、`sessions`（会话及画像）、`messages`（聊天与真实工具记录）、`builds`（方案快照）。Agent 检查点位于 `data/runtime/agent_checkpoints.db`；RAG 向量索引位于 `data/runtime/vector_db/`。启动时不会重置历史。该目录是本机生成的数据，不需提交到源码仓库。

### 数据范围

硬件价格、尺寸和功耗是适合课程展示的参考目录数据，不能用作实时购买报价或具体 SKU 的官方规格保证。游戏与创作指数为课程内部的相对评分，非基准测试或 FPS 预测。兼容性规则检查目录参数，实际购买时需要结合厂商支持列表、BIOS、供电和安装空间核对。系统不自动下单。

## 5. 自检

```powershell
python -m scripts.smoke_test
```

自检使用临时数据库，覆盖 RAG 检索、预算内三套方案、价格求和、跨 Python 进程持久化、已有显卡零成本、不同会话隔离、CSV 导出、冲突配件和预算不足等场景。

命令行演示：

```powershell
python run.py --offline --session defense-demo
```

有关现场展示顺序、核心代码讲解及问答，请查看 `答辩演示指南.md`。
