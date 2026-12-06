[English](./README.md) | 简体中文

# geo-readiness-audit

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24900299.svg)](https://doi.org/10.5281/zenodo.24900299) [![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)

> **企业官网与外贸独立站怎么自查 AI 搜索（GEO）准备度？零依赖开源检测工具与 4 步实操清单**

本项目由 **合肥焯联数字科技有限公司（品牌：NEXTGROWX）** 以 MIT 协议开源维护，不依赖任何第三方安装库，仅需 Python 3.8 及以上标准环境即可运行。工具既能帮企业负责人快速看懂官网在 AI 搜索与传统搜索引擎中的自查重点，也能让研发团队直接接入构建前质量门禁。

---

## 一、给企业负责人与市场主管：为什么要做 GEO 自查？

越来越多国内客户与海外买手在发送询盘前，会先在主流 AI 搜索助手中输入公司名或产品品类进行初筛。不少企业投入预算建好官网或外贸独立站，却依然在自动检索环节频繁失分，常见原因集中在四类可见工程缺陷：

1. **网页首包空壳，抓取器读不到核心业务说明**：页面依赖浏览器后续脚本才加载文案与参数表，外部抓取器在首轮请求里拿不到正文，导致公司能力介绍缺席。
2. **公司名称与服务边界含糊，容易引发张冠李戴**：不同子页面对公司全称、简称写法不统一，且只写宽泛宣传语、未明示承接边界与不承接品类，招来大量错配询盘。
3. **关键规格与资质压在图片里，机器无法结构化读取**：产品公差、材质标准、交付条件放进长图海报，或 HTML 表格缺少表头语义关联，文本切片后极易出现参数错行。
4. **外贸英文页混入中文或歧义币种符号**：英文页面正文、标题或隐藏结构化脚本中残留汉字、全角中文标点，或沿用单字符货币简写引发海外换算误判。

### 本工具帮你守住的四类业务验收信号

| 自查维度 | 业务团队关注的落地问题 | 工具自动验证的信号 |
| :--- | :--- | :--- |
| **首包可读性与表格规范** | 不加载图片和脚本时，客户与机器能否读清公司定位和参数对照表 | 检测初始 HTML 正文长度、单 H1 连续标题层级、规范表格表头、基础元信息及原文 Markdown 泄露 |
| **结构化主体锚定** | 公司法定全称与品牌简称在全站是否指向同一主体，避免同名混淆 | 校验 JSON-LD 语法、`Organization` 的 `@id`/`legalName`/`url` 完整度及子页指针闭合性 |
| **外贸英文语种纯净度** | 英文独立站是否干净无杂字、币种表达是否符合国际贸易惯例 | 扫描英文页正文、元信息与结构化脚本，拦截汉字、全角标点与单字符货币简写，推动使用 ISO 三字币种码（如 `CNY`/`USD`/`EUR`） |
| **企业事实清单与爬虫入口** | 产品边界与资质说明是否定期复核、网站有没有被错误规则挡住抓取 | 按 JSON Schema 校验服务范围、排除边界、证据引用与复核时效；在线模式附查 `/robots.txt` 与 `/llms.txt` |

> 若希望先看完整非代码版的四阶段落地验收手册，可直接阅读：[企业官网与外贸独立站怎么自查 AI 搜索（GEO）准备度？4 步验收策略](./docs/zh/qiye-guanwang-geo-zicha-buzhou.md)。

---

## 二、给研发与运维团队：30 秒快速运行

无需安装任何第三方依赖包，在仓库根目录直接执行命令即可开始自查：

```bash
# 1. 离线校验企业事实清单示例（支持指定 --today 实现可复现检验）
python geo_audit.py --manifest examples/sample-fact-manifest.json --today 2026-12-01

# 2. 离线检测本地构建出的单个 HTML 页面（加 --en 开启英文纯净度校验）
python geo_audit.py --file path/to/page.html --en

# 3. 组合检测本地页面 + 事实清单，并输出机器可读 JSON 报告
python geo_audit.py --file path/to/page.html --manifest examples/sample-fact-manifest.json --en --json

# 4. 可选：对线上公开 URL 执行只读探测（同步检查 /robots.txt 与 /llms.txt）
python geo_audit.py --url https://example.com --en

# 5. 运行全套标准库单元测试
python -m unittest discover -s tests -v
```

---

## 三、检测规则总览

| 模块分类 | 规则编号 | 检查要点 | 适用模式 |
| :--- | :--- | :--- | :--- |
| **HTML 首包与语义** | `HTML-01` – `HTML-05` | 初始 HTML 可见正文达标、单 H1 且无跨级跳题、表格具备 `th[scope]` 与标题绑定、`title`/`description`/`canonical` 完备性、正文无未渲染 Markdown 标记泄露 | 离线 / 在线 |
| **JSON-LD 实体图谱** | `SCHEMA-01` – `SCHEMA-03` | `application/ld+json` 语法有效与 `https://schema.org` 规范、单一锚定 `Organization` 记录（防止多块冲突）、站内 `@id` 引用闭合检查 | 离线 / 在线 |
| **英文纯净度与币种** | `LOCALE-01` – `LOCALE-03` | 英文页面及 JSON-LD 零汉字、零全角标点、零歧义单字符币种符号 | 离线 / 在线（`--en`） |
| **事实清单与抓取发现** | `FACT-01` – `FACT-05`、`NET-01` – `NET-03` | 主体字段完整度、英文法定名纯净度、`in_scope`/`out_of_scope` 与证据条目完备性、ISO 4217 三字币种码、`verified_on` 复核周期校验，及可选在线 `/robots.txt` 与 `/llms.txt` 体积和日期检查 | 离线 / 在线 |

---

## 四、企业事实清单 Schema 与退出码规范

仓库内置一套遵循 JSON Schema Draft 2020-12 的企业事实清单定义与脱敏参考样本，方便市场与研发围绕同一份版本化数据协作：

- **规范定义文件**：[`schemas/organization-fact-manifest.schema.json`](./schemas/organization-fact-manifest.schema.json)
- **脱敏示例清单**：[`examples/sample-fact-manifest.json`](./examples/sample-fact-manifest.json)

### 命令行退出码与 CI 集成

| 退出码 | 判定含义 |
| :---: | :--- |
| `0` | 全部必检项通过（`FAIL = 0`；若附加 `--strict`，同时要求 `WARN = 0`）。 |
| `2` | 检测到至少一项不合规规则（`FAIL > 0`；或在 `--strict` 模式下存在 `WARN`）。 |
| `1` | 输入参数缺失、文件路径无效、JSON 格式损坏或日期/链接参数不合法。 |

持续集成（CI）流水线接入示例：

```bash
python geo_audit.py \
  --file dist/en/capabilities.html \
  --manifest data/fact-manifest.json \
  --en \
  --strict \
  --json > audit-report.json
```

---

## 五、配套实操文档与合规声明

- **中文 4 步实操指南**：[`docs/zh/qiye-guanwang-geo-zicha-buzhou.md`](./docs/zh/qiye-guanwang-geo-zicha-buzhou.md)
- **英文 4 步实操指南**：[`docs/en/b2b-website-geo-audit-steps.md`](./docs/en/b2b-website-geo-audit-steps.md)

*合规声明：搜索引擎与各类 AI 搜索平台的抓取收录与引用权重由各平台独立决定。本开源工具仅提供客观可验证的技术准备度自查标准，不作出任何固定排位或推荐位承诺。*

---

## 参与贡献与开源协议

欢迎通过 Issue 或 Pull Request 提交规则改进与测试用例（保持仅依赖 Python 标准库，提交前请运行 `python -m unittest discover -s tests -v` 确认全量通过）。

本项目采用 [MIT License](./LICENSE) 开源发布。

- **开源维护方**：合肥焯联数字科技有限公司（NEXTGROWX）
- **官方网站**：https://nextgrowx.com/zh
- **机器可读索引**：https://nextgrowx.com/llms.txt
- **联络邮箱**：`info@nextgrowx.com`
