# -*- coding: utf-8 -*-
"""便携版统一命令行入口（打包为 claude-pet-cli.exe，与 claude-pet.exe 共享 _internal 运行库）。

所有子命令按需延迟导入，这样 statusline 等高频轻量命令不会加载 PySide6。

用法：
    claude-pet-cli.exe install-hooks [参数...]
    claude-pet-cli.exe remove-hooks [参数...]
    claude-pet-cli.exe statusline [端口]
    claude-pet-cli.exe pet [参数...]
    claude-pet-cli.exe check
    claude-pet-cli.exe agent [参数...]
    claude-pet-cli.exe run [参数...]     # 带控制台启动桌宠（调试用）
"""

import json
import sys
import time
import urllib.request

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


USAGE = """Claude Pet 命令行工具

用法：
  claude-pet-cli <命令> [参数...]

可用命令：
  install-hooks   安装 Claude Code hooks 与状态栏
  remove-hooks    卸载桌宠写入的 hooks 与状态栏
  statusline      Claude Code 终端状态栏适配器
  pet             遥控桌宠（输入 pet 查看全部子指令）
  check           环境与链路自检
  agent           多设备用量轻量上报器
  run             带控制台窗口启动桌宠（排障用）
"""


def run_statusline(argv):
    """与 claude-pet-statusline.py 行为一致的零依赖状态栏实现。"""
    port = 47828
    if argv:
        try:
            port = int(argv[0])
        except ValueError:
            pass
    raw = sys.stdin.buffer.read()
    try:
        data = json.loads(raw.decode("utf-8") or "{}")
    except Exception:
        data = {}

    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/statusline",
            data=raw,
            headers={"Content-Type": "application/json"},
        )
        urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=0.4).read()
    except Exception:
        pass

    parts = []
    model = (data.get("model") or {}).get("display_name")
    if model:
        parts.append(str(model))
    ctx = (data.get("context_window") or {}).get("used_percentage")
    if ctx is not None:
        parts.append(f"上下文 {float(ctx):.0f}%")
    limits = data.get("rate_limits") or {}
    five = limits.get("five_hour") or {}
    if five.get("used_percentage") is not None:
        text = f"5h {float(five['used_percentage']):.0f}%"
        left = float(five.get("resets_at") or 0) - time.time()
        if left > 0:
            text += f"（{int(left // 3600)}:{int(left % 3600 // 60):02d} 后重置）"
        parts.append(text)
    week = limits.get("seven_day") or {}
    if week.get("used_percentage") is not None:
        parts.append(f"本周 {float(week['used_percentage']):.0f}%")
    cost = (data.get("cost") or {}).get("total_cost_usd")
    if cost:
        parts.append(f"本会话 ≈${float(cost):.2f}")
    sys.stdout.buffer.write(" · ".join(parts).encode("utf-8"))
    return 0


def _call_module_main(module_name, prog, args):
    import importlib
    saved = sys.argv
    sys.argv = [prog] + list(args)
    try:
        mod = importlib.import_module(module_name)
        ret = mod.main()
        return int(ret) if isinstance(ret, int) else 0
    finally:
        sys.argv = saved


def dispatch(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help", "help"):
        print(USAGE.strip())
        return 0

    cmd, rest = args[0].lower(), args[1:]
    if cmd == "install-hooks":
        return _call_module_main("petapp.install_hooks", "install_hooks.py", rest)
    if cmd == "remove-hooks":
        return _call_module_main("petapp.install_hooks", "install_hooks.py", ["--remove"] + rest)
    if cmd == "statusline":
        return run_statusline(rest)
    if cmd == "pet":
        return _call_module_main("petapp.pet_cli", "pet_cli.py", rest)
    if cmd == "check":
        return _call_module_main("petapp.check", "check.py", rest)
    if cmd == "agent":
        return _call_module_main("petapp.agent", "agent.py", rest)
    if cmd == "run":
        return _call_module_main("petapp.main", "main.py", rest)

    print(f"未知命令：{cmd}\n", file=sys.stderr)
    print(USAGE.strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(dispatch())
