# AI 电脑装机顾问 V2.1

基于教师的 `clothing-service-gsd2401` 智能客服教学工程改造，使用 Python、LangChain、Chroma、SQLite 和 Streamlit 实现装机及旧机升级推荐系统。

**公开仓库** [BuiltByChance/ai-pc-build-advisor](https://github.com/BuiltByChance/ai-pc-build-advisor)。原始 V1.0、V2.0 和 V2.0.1 仍保留对应 Git 标签，V2.1 从 `v2.0.1` 继续迭代。

## V2.1 新增功能

| 模块 | 实现 |
|---|---|
| 旧机升级顾问 | 登记完整旧机，锁定必须保留的配件；可替换配件参与候选搜索，生成性能提升、长期升级、最小成本方案及前后相对指标变化 |
| 自定义约束 | 内存/SSD 最低容量、必须预留金额、CPU/GPU 限定品牌、DDR4/DDR5、机箱规格；软品牌偏好只增加排序分 |
| 硬件单品对比 | 支持自然语言或网页选择 2–4 款同类目录配件，查询价格、参数、相对指数及与已知配件的基础兼容结果 |
| 实时 Agent 工作台 | 咨询、配置方案、实时工具执行面板三栏布局，12 个真实 Tools，及时展示事件及结果 |
| RAG 评估 | 30 道人工标注问题，对关键词、向量、混合 RRF 计算 Top-4 命中率、召回率、精确率、MRR，并可检查每题来源 |
| 报告 | 原生 Excel、CSV 与可打印的 A4 中文 PDF，含总览、完整配件清单、每项规则与升级变更 |

原 V2 功能包括 75 款课堂参考硬件、15 篇硬件知识文档（30 个小节知识块）、`text-embedding-v4` 语义向量与中文关键词融合、Chroma、SQLite 检查点和历史会话，全部保留。

## 一键运行

Windows 双击 `启动装机顾问.bat`，脚本优先复用本机 Python 环境；其他电脑建议安装 Python 3.12，并按以下方式启动：

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m streamlit run app.py
```

浏览器地址以终端显示的 Local URL 为准。应用自动初始化目录与业务 SQLite，首次检索自动构建向量索引。可提前运行 `python -m rag.build_kb_index`。

### 大模型与 RAG 配置

复制 `.env.example` 为 `.env` 后使用自己的 API 密钥，也支持系统环境变量。默认自动使用 DashScope 或 DeepSeek 聊天模型。

```env
PROVIDER=dashscope
DASHSCOPE_API_KEY=填写自己的API密钥
DASHSCOPE_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
DASHSCOPE_MODEL=qwen-plus
EMBEDDING_MODE=auto
DASHSCOPE_EMB_MODEL=text-embedding-v4
```

`qwen-plus` 负责自然语言理解和 Agent 决策；`text-embedding-v4` 对文档和问题进行语义向量化。自动模式优先使用已配置的语义模型，接口不可用时明确降级为本地中文 n-gram 向量。本地规则演示无需外部 API，仍执行真实的 SQLite、RAG、推荐算法、价格与导出工具。仓库只包含密钥配置模板。

## 使用方式

1. **新装机**：输入“5000 元预算，主要打游戏，内存至少 32GB，SSD 至少 1TB，预留 500 元”，或在“升级与约束”标签手动设置。算法在强制约束内搜索，软品牌偏好仅影响排序。
2. **旧机升级**：打开“升级与约束”，点“载入 2000 元旧机升级示例”，可直接保存并生成三套升级建议。已有完整目录型号须登记，允许更换的型号勾选，其余型号保持锁定。未知旧配件需要补齐信息。
3. **单品对比**：打开“硬件单品对比”选配件类型和型号，或直接问“RTX 4060 和 RX 7600 对比哪个好？”。已有系统信息足够时，工具也会检查基础兼容。
4. **检索评估**：在“RAG 知识库与评估”选择本地或真实语义 Embedding，运行 30 题评估，查看三种方法的真实指标和单题引用。
5. **报告下载**：工作台可下载全部或单套 Excel/PDF，历史方案也支持下载。Windows 默认尝试嵌入系统雅黑字体；可通过 `PC_ADVISOR_PDF_FONT` 指定可嵌入 TrueType CJK 字体。

## 源码与课程讲解

| 模块 | 文件 |
|---|---|
| 模型 Model I/O、提示词 | `config/llm_factory.py`、`config/constants.py` |
| 结构化画像、强制约束与偏好 | `config/schemas.py`、`services/requirements.py`、`services/constraints.py` |
| 候选组合、Pareto 筛选、升级收益 | `services/recommendation.py` |
| 价格与兼容性 | `services/hardware_service.py` |
| 硬件单品对比 | `services/hardware_compare.py` |
| LangChain Tools | `tools/hardware_tools.py`（12 个工具） |
| Agent、持久化检查点 | `stages/v6_agent.py`（`create_agent`、`SqliteSaver`） |
| 本地规则与业务保障 | `stages/offline_demo.py`、`services/advisor.py` |
| RAG 知识库构建及混合检索 | `rag/build_kb_index.py`、`services/rag_service.py` |
| 检索评价 | `services/rag_evaluation.py`、`data/rag_evaluation.json` |
| SQLite 画像、对话与方案 | `services/database.py` |
| Excel、PDF 报告 | `services/export_service.py`、`services/pdf_report.py` |
| 三栏网页工作台 | `app.py` |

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
python -m scripts.evaluate_rag --mode local
python -m scripts.evaluate_rag --mode dashscope
python -m scripts.live_test
```

前两项测试在独立临时数据库验证 V2 回归及 V2.1 的强制约束冲突、成本、升级锁定、同类单品判断、PDF/Excel 实际数值、跨进程持久化和 30 题 RAG 评估；后两项中的云端评估与 Live Test 需要真实 API 密钥。

本次真实语义向量实测（30 道课堂人工标注问题，Top-4 知识块按唯一来源统计）：

| 方法 | 命中率 | 召回率 | 精确率 | MRR |
|---|---:|---:|---:|---:|
| 关键词 | 100% | 88.89% | 51.94% | 0.9778 |
| text-embedding-v4 向量 | 100% | 88.89% | 53.89% | 0.9833 |
| 混合 RRF | 100% | 87.22% | 52.50% | 1.0000 |

本次样本上混合检索的首个相关来源排名更高，召回和精确率没有全面超过单一方法。结果仅用于该知识库和该标注集的课堂验证，用户可以重新运行评估或修改问题集合。

所有版本目录的 `data/runtime/` 独立，包含 `advisor.db`、Agent 检查点和 Chroma 索引。Git 忽略运行时数据、虚拟环境、个人 `.env` 和生成报告。**目录价格、规格、供电上限和相对性能指数均为课程参考数据**；实际购买需核对具体 SKU、厂商兼容列表、功耗、尺寸、实时价格及真实基准测试结果。

现场演示参考《答辩演示指南》。
