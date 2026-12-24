# 未元行情 · Weiyuan Market

基于 [VeighNa 4.6.0](https://github.com/vnpy/vnpy/tree/4.6.0) 的 macOS A 股与期货研究桌面应用。支持沪深京行情、财报对比、组合回测与本地模拟账户。真实券商网关默认未配置，模拟操作不会提交真实委托。

## 快速开始

在 Apple Silicon Mac 上安装 Git 和 [uv](https://docs.astral.sh/uv/)，然后执行以下命令。

```sh
git clone --recurse-submodules https://github.com/cixiy1/weiyuan-market.git
cd weiyuan-market
uv venv --python 3.14 .venv
uv pip install -r requirements.lock
uv pip check
./启动研究台.command
```

若已克隆但没有拉取框架源码，先运行 `git submodule update --init --recursive`。项目通过子模块固定 vn.py 版本，GitHub 的 ZIP 下载不包含子模块。首次同步需要联网，等待自选日线与分钟线下载完成再运行回测。

## 功能入口

| 入口 | 用途 |
| --- | --- |
| 市场与选股 | 代码、名称或拼音搜索，多条件筛选与因子排序 |
| 行业与概念、财务数据 | 查看板块成分、主要指标与财务三表摘要 |
| A 股分析 | K 线、分时、复权、MA、布林带、MACD、KDJ、RSI |
| 组合回测 | 初始等权组合、均线参数比较、样本外验证和本地岭回归 |
| 模拟与预警 | 模拟限价委托、T+1、费用估算、仓位限制和价格提醒 |
| 复盘与设置 | 市场复盘、数据核对、备份与登录启动选项 |
| 期货行情与模拟 | 国内期货自选、日线与分钟 K 线、独立模拟资金、多空持仓与成交记录 |

### 国内期货练习

打开研究台的「期货行情与模拟」。输入新浪连续代码（如 RB0、IF0）查看行情，选择具体月份（如 RB2705）练习开多、开空、平多、平空。月份合约到期后需自行更换，建议提前模拟平仓。页面可见时约每 3 秒请求一次快照，每分钟刷新最近 120 根日线或 5、15、60 分钟线。源时间取自新浪，夜盘日期可能与本地日历不同。

期货模拟账户初始 100 万元，与 A 股分开。按快照最新价立即模拟成交，默认拒绝超过 60 秒或时间超前的报价。收盘后可手动勾选「允许旧快照练习」，成交仍会记入同一模拟账户。无报价时无法成交。默认保证金率 15%，单边手续费每手 3 元，乘数与费率均为练习假设，开仓前可自行修改。单合约只持一个方向，加仓按手数加权。未模拟滑点、盘口撮合、逐日结算、强平、交割或自动换月。没有连接期货公司，不会发送实盘指令。

本机自选及账户保存在 `runtime/.vntrader/futures_paper.json`，随研究台备份。运行 `.venv/bin/python check_futures.py --live` 可用临时账户检查行情与模拟操作。

新浪财经快照可能延迟。全市场列表分批更新，自选股在设定时段约每三秒轮询。东方财富提供财报摘要。历史数据受接口窗口限制，模拟成交采用简化规则。详见[使用说明](使用说明.md)。

## 本机检查与打包

```sh
.venv/bin/python check_paper.py
.venv/bin/python check_repair.py
.venv/bin/python check_broker.py
.venv/bin/python check_startup.py
./build_app.command
```

生成的应用位于 `.build/out/未元行情.app`。将其放在项目根目录可复用原来的 `runtime/`。仓库只保存源码和构建说明，忽略本机环境、行情库、账户配置、报告、备份及打包产物。升级或迁移前请另行备份运行数据。上游授权见 [vn.py MIT License](https://github.com/vnpy/vnpy/blob/4.6.0/LICENSE)。
