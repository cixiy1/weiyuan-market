# 未元行情 · 期货与期权

面向 macOS 的国内衍生品模拟工作台，使用 [VeighNa 4.6.0](https://github.com/vnpy/vnpy/tree/4.6.0) 事件引擎、PySide6 和 pyqtgraph。首页同时显示期货和期权，提供模拟持仓、条件策略、运行记录及本机 Agent 接口。没有连接期货公司或实盘下单通道。

## 启动

在 Apple Silicon Mac 上安装 Git 和 [uv](https://docs.astral.sh/uv/)，进入包含本版源码的项目目录后运行以下命令。

```sh
git submodule update --init --recursive
uv venv --python 3.14 .venv
uv pip install -r requirements.lock
./启动研究台.command
```

在首页选中具体月份合约或期权，点击「策略与回测」，保存后按「启动自动化」。行情在窗口最小化时持续监测。自动化默认暂停，Agent 默认只读。策略使用新浪公开快照，约每 3 秒请求一次，可能延迟或缺失。电脑休眠和应用退出期间无法监测。

详见[操作与接口说明](使用说明.md)。在项目根目录执行以下命令可读取运行中的桌面应用。

```sh
.venv/bin/python agent.py '{"op":"snapshot"}'
```

## 测试与打包

```sh
QT_QPA_PLATFORM=offscreen .venv/bin/python check_automation.py
QT_QPA_PLATFORM=offscreen .venv/bin/python check_futures.py --live
./build_app.command
```

第一项为离线策略及本机接口测试，第二项联网验证示例合约、K 线和界面。测试使用临时账本。示例月份合约到期后需要更新。打包输出在 `.build/out/未元行情.app`。放在含有 `runtime/` 的项目根目录即可复用已有模拟账本，其他位置默认使用 `~/Library/Application Support/未元行情/`。上游授权见 [vn.py MIT License](https://github.com/vnpy/vnpy/blob/4.6.0/LICENSE)。
