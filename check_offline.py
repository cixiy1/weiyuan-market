"""Repeatable offline acceptance suite. No outside account or market access."""

import os
import platform
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
APP = ROOT / "未元行情.app"
BIN = APP / "Contents/MacOS/未元行情"


def main():
    if not __debug__:
        raise RuntimeError("验收需要启用断言")
    rows = []
    failed = False
    with TemporaryDirectory(prefix="wy-offline-") as home:
        env = {
            **os.environ,
            "QT_QPA_PLATFORM": "offscreen",
            "VEIGHNA_TEST_HOME": home,
            "PYTHONOPTIMIZE": "0",
        }
        cases = [
            (
                "模拟账本与桌面操作",
                ["check_futures.py", "--offline"],
                "desktop PASS",
                "合成 16 个合约与 120 根 K 线，开平仓、期权限制、策略编辑、回放与风控窗口",
            ),
            (
                "策略与 Agent",
                ["check_automation.py"],
                "local Agent PASS",
                "价格、均线、止盈止损、冷却、重启、只读拦截与本机套接字",
            ),
            (
                "回测与目标仓位",
                ["check_lab.py"],
                "request replay and holdout PASS",
                "下一根开盘成交、参数比较、样本外隔离、重试保护与风险限额",
            ),
            (
                "CTP 本地联调",
                ["check_ctp.py"],
                "CTP login rejection, stale data, worker failure PASS",
                "登录拒绝、重连、去重、账户隔离、行情超时、休眠后首笔、进程异常退出与重启",
            ),
        ]
        if BIN.exists():
            cases.append(
                (
                    "应用内原生库",
                    ["check_ctp.py", "--packaged", str(BIN)],
                    "packaged CTP native APIs PASS",
                    "检查原生库版本，桌面通过 QProcess 启动应用内 CTP 子进程，仅使用本机回环地址",
                )
            )
        for title, args, marker, description in cases:
            run = subprocess.run(
                [sys.executable, *args, "--self-check"],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            ok = (
                run.returncode == 0
                and marker in run.stdout
                and "Traceback" not in run.stderr
            )
            failed |= not ok
            rows.append((title, ok, description))
            print(title, "PASS" if ok else "FAIL", flush=True)
            if not ok:
                print(run.stdout, run.stderr)
        if BIN.exists():
            signed = (
                subprocess.run(
                    ["codesign", "--verify", "--deep", str(APP)],
                    timeout=30,
                    check=False,
                ).returncode
                == 0
            )
            rows.append(
                (
                    "macOS 应用签名完整性",
                    signed,
                    "本地 codesign 深度验证，不代表苹果公证",
                )
            )
            failed |= not signed
        elif "--require-app" in sys.argv:
            failed = True
            rows.append(("macOS 应用", False, "项目根目录未找到打包应用"))
    out = ROOT / ".build" / "离线验收.md"
    out.parent.mkdir(exist_ok=True)
    report = [
        "# 未元行情 · 离线验收",
        "",
        f"{datetime.now(ZoneInfo('Asia/Shanghai')):%Y-%m-%d %H:%M:%S}  北京时间  ·  {platform.system()} {platform.machine()}  ·  Python {platform.python_version()}",
        "",
        f"**通过 {sum(ok for _, ok, _ in rows)} / {len(rows)} 组**",
        "",
        "| 检查项 | 结果 | 验证范围 |",
        "| --- | --- | --- |",
    ]
    for name, ok, scope in rows:
        report.append(f"| {name} | {'通过' if ok else '未通过'} | {scope} |")
    report += [
        "",
        "所有模拟操作均在临时账本中完成。行情输入使用合成数据，CTP 测试使用本地回环与模拟回调。未连接 SimNow 或期货公司，未验证外部认证、真实订阅、资金持仓一致性或委托成交。",
        "",
        "在项目根目录执行 `.venv/bin/python check_offline.py --require-app` 可重新验收。",
    ]
    out.write_text("\n".join(report) + "\n", encoding="utf8")
    print(out)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
