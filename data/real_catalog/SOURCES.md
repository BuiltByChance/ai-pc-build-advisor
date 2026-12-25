# 真实硬件数据来源和字段说明

数据快照 2026-W51，覆盖 2026-10-11 至 2026-12-20 的周末记录。

| 文件 | 行数 | 用途 |
| --- | ---: | --- |
| market_latest.csv | 2,330 | 按 (site, product_id) 去重后的最新市场记录，2,184 个条目有报价 |
| market_weekly.csv | 9,480 | 按周市场快照，9,243 条有报价 |
| verified_specs.csv | 126 | CPU/GPU/主板/内存/存储/电源/机箱详细规格及核验日期 |
| active_import.csv | 60 | 51 个新增具体型号、9 个原有 CPU 的价格更新，自动初始化数据用 |
| active_provenance.csv | 60 | 推荐目录导入记录的原始美元金额、价格链接及规格依据 |
| expanded_catalog.json | 679 新增型号 | 具体规格、价格、Blender 测量、部分游戏测量与来源链接 |

## 扩展推荐库（2026-12-25）

默认目录共 739 款，包括 60 个早期有公开价格来源的型号及 679 个扩展型号。排除 66 个仅有课程模拟价格的历史条目和对应的课程模拟价格历史。仅在历史数据库已有会话需要时保留不可新购的旧 ID。用于回归原课程版本的 `hardware.csv` 仍可通过显式测试模式加载。

- **BuildCores OpenDB** — [固定规格快照](https://github.com/buildcores/buildcores-open-db/tree/c179cc38e279fef02162d75b94bd9630fc7e5cb0)。按 UPC/EAN 或制造商料号精确连接 Pricify 的具体 SKU，限制必要兼容性字段齐全的产品。OpenDB 数据及其衍生规格适用 [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/)，适合署名的非商业课程用途。
- **Blender Open Data** — [CPU 数据查询](https://opendata.blender.org/benchmarks/query/?compute_type=CPU&blender_version=4.5.0&group_by=device_name) 和 [GPU 数据查询](https://opendata.blender.org/benchmarks/query/?compute_type=OPTIX&compute_type=CUDA&compute_type=HIP&compute_type=ONEAPI&blender_version=4.5.0&group_by=device_name)。按芯片设备匹配，至少 3 份公开提交，保留中位数、样本数和来源链接。这是渲染基准，同芯片不同品牌 SKU 的成绩可能不同。相对游戏指数依然是模型估计。
- **Open GPU Benchmarks** — [公开游戏测量记录](https://opengpubenchmarks.com/api/v1/official.json)，CC BY 4.0。选取无帧生成桌面 GPU 匹配芯片的记录，保留游戏、分辨率、画质、CPU、缩放方式、平均 FPS、低位帧率及日期。
- 官方散热器规格及美国列价取自 [UX400 ARGB Sync](https://thermaltakeusa.com/products/ux400-argb-sync-cpu-cooler-cl-p142-al12sw-a)、[UX200 SE](https://thermaltakeusa.com/products/ux200-se-argb-lighting-cpu-cooler-cl-p105-al12sw-a)、[ASTRIA 400](https://thermaltakeusa.com/products/astria-400-argb-lighting-cpu-cooler-white-cl-p138-ca12sw-a)，采集时官网列价显示缺货。RTX 4060 V2 OC 补充由 [ASUS 规格](https://www.asus.com/sg/motherboards-components/graphics-cards/dual/dual-rtx4060-o8g-v2/techspec/)、[NVIDIA 芯片功耗](https://gcp-cdnx.nvidia.com/en-us/geforce/graphics-cards/40-series/rtx-4060-4060ti/) 和 [Newegg 第三方单品列价](https://www.newegg.com/asus-dual-rtx4060-o8g-v2-geforce-rtx-4060-8gb-graphics-card-double-fans/p/N82E16814126725) 对应。该旧型号第三方列价偏高，主要补充已有配件咨询场景。

`expanded_catalog.json` 中的 OpenDB 衍生数据依照 CC BY-NC-SA 4.0 发布。署名与上游许可保留如下。Data from [BuildCores OpenDB](https://github.com/buildcores/buildcores-open-db), source commit `c179cc38e279fef02162d75b94bd9630fc7e5cb0`, licensed under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/legalcode). Changes include selecting compatible product records, joining prices and benchmarks, normalizing units and fields, and adding derived recommendation metrics. See the upstream [licensing notice](https://github.com/buildcores/buildcores-open-db/blob/c179cc38e279fef02162d75b94bd9630fc7e5cb0/NOTICE.md). 其他数据来源的署名及许可分别见本页相应条目。

## 出处及许可

- **Pricify (pricify.ai)** — [PC hardware prices: weekly open data](https://github.com/pricify-ai/pc-hardware-prices/tree/4c565ddf507e566e427b1e64020ebf4198c86b22)。数据快照提交 4c565ddf507e566e427b1e64020ebf4198c86b22，CC BY 4.0。原始数据按周来自美国零售商，项目将 JSON 转成 CSV，合并并去重，添加人民币折算列及本项目类别映射。原始链接和每周记录保留。许可 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。
- **TechFuelHQ / iBlessi** — [PC Builder Parts Dataset](https://github.com/iBlessi/pc-builder-parts/tree/bf3a2c62b9fd1354c6e4425d35ad0d327d9f6304)，提交 bf3a2c62b9fd1354c6e4425d35ad0d327d9f6304，CC BY 4.0。规格 JSON 整理为表格，并选取可准确匹配的型号用于推荐目录。部分早期条目未提供单品链接，保留数据集链接。
- **国家外汇管理局** — [人民币汇率中间价](https://www.safe.gov.cn/AppStructured/hlw/RMBQuery.do)，2026-12-18 每 100 美元为 670.60 元人民币。全表使用固定的 6.7060 统一折算，以便不同周的美元价格比较。四舍五入为人民币整数。
- 厂商补充核验： [Intel Core Ultra 5 225F](https://www.intel.com/content/www/us/en/products/sku/241069/intel-core-ultra-5-processor-225f-20m-cache-up-to-4-90-ghz/specifications.html)、[ASUS Dual RTX 5060](https://www.asus.com/ea/motherboards-components/graphics-cards/dual/dual-rtx5060-o8g/techspec/)、[ASUS Dual RTX 5060 Ti](https://www.asus.com/us/motherboards-components/graphics-cards/dual/dual-rtx5060ti-o8g/techspec/)、[Thermaltake Toughpower GT 850W](https://thermaltakeusa.com/products/toughpower-gt-850w-atx-3-1-us-ps-tpt-0850fnfagu-3)、[TOUGHAIR 310](https://thermaltakeusa.com/products/toughair-310-cpu-cooler-cl-p074-al12bl-a)、[UX150](https://thermaltakeusa.com/products/ux150-argb-sync-cpu-cooler-cl-p146-ca13sw-a)、[UX150-L](https://thermaltakeusa.com/products/ux150-l-argb-sync-cpu-cooler-cl-p147-ca13sw-a)。三个散热器的美国官网标价当时显示缺货，供兼容性及价格参考。

## 数据适用范围

市场表中的 price_usd 为来源 week_close，即周末当天最低报价。price_cny_ref 是固定汇率折算，未含运费、税费等，也不代表中国大陆电商实时价格。空白表示该周无报价，不补 0，不从其他型号推算。历史数据并不保证同一款硬件今天还有库存。按站点与产品 ID 区分不同 SKU，未将同芯片的多种品牌/型号合并。

市场记录只含公开源提供的字段，产品名称可能注明容量与类型，不能据此补造未公布的供电、尺寸等信息。推荐库仅导入必要字段充足的型号及指定的参考模型参数。CPU/GPU 评分属于相对指数，真实性能测量另附原始分值。缺少 PPT 的部分 CPU 按 TDP 进行保守功耗估算，主板负载上限也是课堂兼容性模型参数。散热器厂家标称功率受具体工况影响。

新安装或既有 V3.1 数据库会自动一次性应用快照。已有硬件 ID 的价格仅在原始课程来源时更新，其他手工维护价格及历史方案均保留。历史版本回归可设置 PC_ADVISOR_BASELINE_CATALOG=1 在新的临时数据库中加载原课程数据。

## 市场表常用字段

- product_id、site：数据源稳定标识，共同作为去重键。
- name、maker、model、part_number、upc：产品名称、制造商、型号、料号、条码（来源未提供时为空）。
- week、observed_on：周编号、该周末日期。
- price_usd、price_cny_ref：美国周末最低价（美元）、按固定汇率折算的人民币整数。
- weekly_low_usd、weekly_high_usd、typical_usd：来源当周低/高点与末日典型价格。
- retailers、lowest_store、source_url：有库存的零售商数量、最低价商家、原始产品页。
