# small-cap-deepdive

<!-- generated:languages -->
[English](README.md) | **简体中文**
<!-- /generated:languages -->

这个 Claude Code 技能帮投资者读 SEC 文件，给美股小盘股和微盘股做尽调。

输入股票代码，先查公司披露的风险。通过初筛后，报告会给出估值，也会列出不支持投资判断的证据。如果想找一批公司，可以按主题、分拆上市或多名内部人集中买入来筛选，再看候选名单和排名。

<!-- generated:badges -->
[![Claude Code: Skill](https://img.shields.io/badge/Claude%20Code-Skill-D97757)](https://docs.claude.com/en/docs/claude-code/skills)
[![Version: v3.1.0](https://img.shields.io/badge/Version-v3.1.0-blue)](CHANGELOG.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-green)](LICENSE)
[![Config Schema: v2](https://img.shields.io/badge/Config%20Schema-v2-informational)](CONFIG.md)
[![Depends: edgartools MIT](https://img.shields.io/badge/Depends-edgartools%20MIT-green)](https://github.com/dgunning/edgartools)
[![Built with: skill-smith](https://img.shields.io/badge/Built%20with-skill--smith-blueviolet)](https://github.com/DaizeDong/skill-smith)
<!-- /generated:badges -->

![工作流程](docs/diagrams/workflow-en.png)

## 怎么筛选公司

Python 脚本检查公司能否持续经营、可转债融资条款、重大内控缺陷和客户集中度，计算估值，并列出哪些风险会挡住「买入」评级。对通过初筛的公司，模型会参考同类公司的历史表现，查找可能推翻投资判断的证据。一轮筛选下来，可能没有一家公司获评「买入」。

它不覆盖大盘股，不是卖方研报，不做因子或量化筛选，不给交易信号，也不下单；它给出的评级也没有被证明有预测优势。为什么这样分工、放弃了哪些别的做法，见 [PHILOSOPHY.md](PHILOSOPHY.md)（英文）。

## 同类项目

<!-- generated:comparison -->
| 项目 | 从什么入手 | 能拿到什么 |
|---|---|---|
| **[small-cap-deepdive](skills/small-cap-deepdive/SKILL.md)** | 一只美股小盘股、一个主题、分拆上市或多名内部人集中买入 | 先列出披露的风险。触发淘汰条件就说明原因，通过后再写估值和反证。已评分的报告可以排序。 |
| [SEC Diligence](https://github.com/g-denn/sec-diligence#what-makes-it-useful) | 公司名称和 SEC 识别码（CIK），或一份申报文件的链接或编号 | 逐项注明出处，分清公司披露的事实、分析者的推断和仍待核实的问题 |
| [sekd](https://github.com/Amezco-Group-LLC/sekd#what-it-does) | 在终端输入一只美股的代码 | 股权稀释风险报告，列出流通在外股数的变化、储架注册和按市价增发情况 |
| [Analyst Kit](https://github.com/mohitjandwani/analyst-kit#whats-inside) | 选一只股票做公司研究，或选一个趋势做主题研究 | 研究个股时梳理投资理由、估值和催化因素，研究主题时梳理价值链及受益方 |

资料核对日期为 2026-12-06，项目链接指向各自的说明。

- 在全新的配置中，Claude Code 2.1.337 从本地仓库安装并启用了插件。可在仓库根目录运行 `claude plugin install small-cap-deepdive --marketplace ./` 复现。 (2026-12-06, [marketplace.json](.claude-plugin/marketplace.json))
<!-- /generated:comparison -->

## 安装

<!-- generated:install -->
```text
/plugin install small-cap-deepdive --marketplace DaizeDong/small-cap-deepdive
```

```bash
npx skills add DaizeDong/small-cap-deepdive
```
<!-- /generated:install -->

研究脚本需要读取插件根目录下的 `layout.json` 和 `config.schema.json`。如果安装工具只复制了技能目录，请克隆完整仓库，运行仓库里的脚本。首次使用时，装好 Python 依赖和 fleet-guards，建一个私有 Git 仓库存研究结果，再设置 SEC 请求使用的 User-Agent。具体步骤见[首次配置](CONFIG.md#first-setup)（英文）。

## 用法

```
/small-cap-deepdive theme "railcar leasing"
/small-cap-deepdive ticker <ticker>
/small-cap-deepdive events spinoffs
/small-cap-deepdive rank
```

直接用自然语言说也行（比如「把这只股票当小盘股深挖一下」）。每个入口和对应的命令见 [SKILL.md](skills/small-cap-deepdive/SKILL.md)（英文）。

## 局限

- 文件数据比实际报送晚一到四天；yfinance 和 OpenInsider 免费，但只是图方便的数据源，不稳定。EDGAR Form 4 模式还没实现。
- 主题流程的 Gate 2 和深挖的并行分发要靠配置好的 Workflow 宿主来跑；拿不到它的结果，这两步就一直算未完成。
- 真实的配置、报告和判定账本只放在 PRIVATE 伴生仓里，从不进这个仓库；伴生仓的布局声明在 [layout.json](layout.json)。
- 校准要等判定到期才能做；账本还没打分时，校准情况就是未知。

## 文档

<!-- generated:docs -->
- [CONFIG.md](CONFIG.md)（英文）
- [PHILOSOPHY.md](PHILOSOPHY.md)（英文）
- [ROADMAP.md](ROADMAP.md)（英文）
<!-- /generated:docs -->
- [CHANGELOG.md](CHANGELOG.md)（英文）

## 致谢与引用

本仓库用 [skill-smith](https://github.com/DaizeDong/skill-smith)（MIT）构建，small-cap-deepdive 使用自己的 [LICENSE](LICENSE)。引用 small-cap-deepdive 请用 [CITATION.cff](CITATION.cff)（GitHub 上的 "Cite this repository"）。
