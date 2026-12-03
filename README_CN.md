# small-cap-deepdive

<!-- generated:languages -->
[English](README.md) | **简体中文**
<!-- /generated:languages -->

一个 Claude Code skill，从 SEC 文件出发研究没人盯的美股小盘股和微盘股：按主题、代码或事件圈出候选公司，机械地筛掉文件里的风险，再为每家公司写一份可证伪的报告，交给人去做尽调。

<!-- generated:badges -->
[![Claude Code: Skill](https://img.shields.io/badge/Claude%20Code-Skill-D97757)](https://docs.claude.com/en/docs/claude-code/skills)
[![Version: v2.0.1](https://img.shields.io/badge/Version-v2.0.1-blue)](CHANGELOG.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-green)](LICENSE)
[![Config Schema: v1](https://img.shields.io/badge/Config%20Schema-v1-informational)](CONFIG.md)
[![Depends: edgartools MIT](https://img.shields.io/badge/Depends-edgartools%20MIT-green)](https://github.com/dgunning/edgartools)
[![Built with: skill-smith](https://img.shields.io/badge/Built%20with-skill--smith-blueviolet)](https://github.com/DaizeDong/skill-smith)
<!-- /generated:badges -->

![工作流程](docs/diagrams/workflow-en.png)

## 它能做什么，不做什么

它是一个排雷扫描器，上面加了一层有纪律的判断。确定性的 Python 负责取数：EDGAR 全文检索、XBRL 财务数据、Form 4 内部人交易和信息披露事件；再套上一票否决项（持续经营疑虑、死亡螺旋式可转债、重大内控缺陷、客户集中度），算出估值和机械的 `buy_eligible` 门槛。之后模型按一份写好的评分细则下判断，细则里带基准概率，还强制要求去找反证。一个都不买，也是合法结果。

它不覆盖大盘股，不是卖方研报，不做因子或量化筛选，不给交易信号，也不下单；它给出的评级也没有被证明有预测优势。为什么这样分工、放弃了哪些别的做法，见 [PHILOSOPHY.md](PHILOSOPHY.md)（英文）。

## 安装

<!-- generated:install -->
```text
/plugin install github:DaizeDong/small-cap-deepdive
```
<!-- /generated:install -->

然后装好依赖，并建好 PRIVATE 伴生仓。你的配置和每一次真实运行的产出都放在那里：

```bash
pip install -r requirements.txt
pip install -e "$(git config --get fleet.guards)"   # companion resolver
```

[CONFIG.md](CONFIG.md#first-setup)（英文）讲了伴生仓怎么建、唯一的必填项（`settings /sec/user_agent`，SEC 要求每个请求都带上它）、每个可选项和它的默认值，以及就绪检查。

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
- 真实的配置、报告和判定账本只放在 PRIVATE 伴生仓里，从不进这个仓库；伴生仓的布局声明在 [storage.contract.json](storage.contract.json)。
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
