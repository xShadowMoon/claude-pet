# -*- coding: utf-8 -*-
"""通过命令行控制桌宠、面板和小组件。

不管你在用 chat、Cowork、还是在剪视频，敲一句就能让桌宠换状态。
任何能跑命令的东西都能调它，脚本、快捷方式、别的程序都行。

用法：
    pet.bat focus               开始专注，计时器一起启动
    pet.bat rest                休息
    pet.bat working             在干活
    pet.bat thinking            在想事情
    pet.bat done                完成，庆祝一下
    pet.bat done "编译过了"      完成，并且让她说这句话
    pet.bat failed              出错了
    pet.bat waiting             等你确认
    pet.bat wave                挥个手，用来确认她还活着
    pet.bat idle                回到待机
    pet.bat say "你好"           让她说一句话
    pet.bat run <命令>           帮你跑一条命令：跑完庆祝、失败了晕一下，还告诉你花了多久
    pet.bat usage               看额度还剩多少、今天用了多少
    pet.bat sessions            看每个 Claude / Codex 会话在干什么
    pet.bat panel [页]           打开面板：额度 / 统计 / 会话 / 电脑 / codex
    pet.bat widget <名字> <值> [秒]   在面板里放个小组件，比如 pet.bat widget 构建 通过 600
    pet.bat status              打印她现在的状态
    pet.bat                     列出所有能用的词
"""

import json
import subprocess
import sys
import time
import urllib.request

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

DEFAULT_PORT = 47828

# 顺手的说法 -> 桌宠认识的事件名
ALIASES = {
    "focus": "focus", "专注": "focus", "start": "focus",
    "rest": "rest", "休息": "rest", "break": "rest",
    "working": "tool_edit", "干活": "tool_edit", "work": "tool_edit",
    "running": "tool_bash", "跑命令": "tool_bash",
    "thinking": "prompt", "想": "prompt", "think": "prompt",
    "reading": "tool_read", "看": "tool_read",
    "web": "tool_web", "查": "tool_web",
    "done": "done", "完成": "done", "ok": "done",
    "failed": "tool_failed", "报错": "tool_failed", "error": "tool_failed",
    "waiting": "waiting", "等": "waiting",
    "wave": "wave", "挥手": "wave", "hi": "wave",
    "idle": "wake", "待机": "wake", "wake": "wake",
    "away": "away", "back": "back",
}
SPECIAL = ["say", "run", "usage", "sessions", "panel", "widget", "agent", "status"]

# 这几个是"桌宠自己的"事件，不该被算进 Claude Code 的统计
LOCAL_DONE = {"done": "cmd_done", "tool_failed": "cmd_failed", "tool_bash": "cmd_start"}


def read_port():
    try:
        from PySide6.QtCore import QSettings
        return int(QSettings("ClaudePet", "ClaudePet").value("port", DEFAULT_PORT))
    except Exception:
        return DEFAULT_PORT


def call(path, port, body=None, timeout=3):
    url = f"http://127.0.0.1:{port}{path}"
    data = json.dumps(body or {}).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "ignore"))


def tell(port, event, text):
    """通知桌宠，连不上也不要紧。"""
    try:
        call(f"/e/{event}", port, {"text": text})
        return True
    except Exception:
        return False


def clip(text, n):
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def spent(seconds):
    s = int(seconds)
    if s < 60:
        return f"{s} 秒"
    if s < 3600:
        return f"{s // 60} 分 {s % 60} 秒"
    return f"{s // 3600} 小时 {(s % 3600) // 60} 分"


def usage():
    print(__doc__.strip())
    print()
    print("能用的词：")
    print("  " + "  ".join(sorted(ALIASES) + SPECIAL))


def not_running(port, err):
    print(f"连不上桌宠（端口 {port}）：{err}")
    print("先双击 run.bat 把她打开。")
    return 1


def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help", "help"):
        usage()
        return 0

    word = args[0].strip().lower()
    rest = args[1:]
    port = read_port()

    if word == "status":
        try:
            st = call("/status", port)
        except Exception as err:
            return not_running(port, err)
        print(f"她现在：{st.get('state')}（常驻 {st.get('base')}）")
        return 0

    if word in ("usage", "额度", "用量"):
        try:
            u = call("/usage", port)
        except Exception as err:
            return not_running(port, err)
        for line in u.get("lines") or ["还没拿到额度数据，等几秒再试"]:
            print(line)
        codex = u.get('codex') or {}
        if codex.get('enabled'):
            print('Codex：' + (codex.get('brief') or '等待用量记录'))
        return 0

    if word in ("sessions", "会话"):
        try:
            data = call("/sessions", port)
        except Exception as err:
            return not_running(port, err)
        sessions = data.get("sessions") or []
        if not sessions:
            print("现在没有 Claude / Codex 会话。")
        for s in sessions:
            provider = 'Codex' if s.get('provider') == 'codex' else 'Claude'
            line = f"● [{provider}] {s.get('name')}：{s.get('status')}"
            if s.get("activity"):
                line += f" · {s['activity']}"
            print(line)
            if s.get("facts"):
                print(f"    {s['facts']}")
        return 0

    if word in ("say", "说"):
        if not rest:
            print("用法：pet.bat say \"想让她说的话\"")
            return 2
        try:
            call("/e/say", port, {"text": " ".join(rest)})
        except Exception as err:
            return not_running(port, err)
        return 0

    if word in ("panel", "面板"):
        try:
            call("/e/panel", port, {"text": rest[0] if rest else ""})
        except Exception as err:
            return not_running(port, err)
        return 0

    if word in ("widget", "小组件"):
        if len(rest) < 2:
            print("用法：pet.bat widget <名字> <值> [多少秒后自动消失]")
            return 2
        body = {"id": rest[0], "title": rest[0], "value": rest[1]}
        if len(rest) > 2:
            try:
                body["ttl"] = float(rest[2])
            except ValueError:
                pass
        try:
            call("/widget", port, body)
        except Exception as err:
            return not_running(port, err)
        print(f"放好了：{rest[0]} = {rest[1]}")
        return 0

    if word in ("agent", "接入"):
        import argparse
        p = argparse.ArgumentParser(prog="claude-pet-cli agent", description="通用 Agent 状态与用量汇报")
        p.add_argument("agent_name", help="Agent 名称（如 cursor / gemini_cli / opencode / my_agent）")
        p.add_argument("state", help="状态：thinking / working / waiting / done / failed / idle")
        p.add_argument("title", nargs="*", help="可选：当前任务标题或气泡文案")
        p.add_argument("--tokens", type=int, default=0, help="可选：本次消耗 Token 数")
        p.add_argument("--cost", type=float, default=0.0, help="可选：本次估算美元费用")
        p.add_argument("--model", default="", help="可选：使用的模型名")
        p.add_argument("--project", default="", help="可选：所属项目名")
        parsed = p.parse_args(rest)
        body = {
            "agent": parsed.agent_name,
            "state": parsed.state,
            "title": " ".join(parsed.title).strip(),
            "tokens": parsed.tokens,
            "cost": parsed.cost,
            "model": parsed.model,
            "project": parsed.project,
        }
        try:
            call("/agent/event", port, body)
        except Exception as err:
            return not_running(port, err)
        print(f"已通知 Hanaki：[{parsed.agent_name}] {parsed.state}")
        return 0

    if word in ("run", "跑"):
        if not rest:
            print("用法：pet.bat run <命令>，比如 pet.bat run npm test")
            return 2
        line = " ".join(rest)
        tell(port, "cmd_start", f"在跑：{clip(line, 36)}")
        start = time.time()
        try:
            code = subprocess.call(line, shell=True)
        except KeyboardInterrupt:
            code = 130
        took = spent(time.time() - start)
        if code == 0:
            tell(port, "cmd_done", f"跑完了，用了 {took}：{clip(line, 26)}")
        else:
            tell(port, "cmd_failed", f"失败了（退出码 {code}，{took}）：{clip(line, 22)}")
        return code

    if word in ("slice", "切图"):
        import argparse
        from petapp.common import ASSET_DIR
        from petapp import sprite_slicer
        p = argparse.ArgumentParser(prog="pet.bat slice", description="将 AI 像素精灵表切成透明 GIF")
        p.add_argument("image", help="AI 生成的 3x3 九宫格或 1x4 走路精灵表图片路径")
        p.add_argument("--layout", choices=("auto", "3x3", "walk"), default="auto",
                       help="精灵表排版：auto（自动识别）/ 3x3 / walk（1x4 走路条）")
        p.add_argument("--out", default=ASSET_DIR, help="输出目录（默认 assets/）")
        p.add_argument("--grid", type=int, default=80, help="逻辑像素网格尺寸（默认 80）")
        p.add_argument("--size", type=int, default=240, help="输出 GIF 尺寸（默认 240）")
        parsed = p.parse_args(rest)
        written = sprite_slicer.slice_sheet_to_assets(
            parsed.image, parsed.out, layout=parsed.layout,
            pixel_grid=parsed.grid, out_size=parsed.size,
        )
        print(f"切图完成，已导出 {len(written)} 个动作到 {parsed.out}：")
        for name in written:
            print(f"  - {name}")
        print("如桌宠正在运行，右键 → 外观与位置 → 角色素材 → 重新加载素材 即可立即生效。")
        return 0

    event = ALIASES.get(word)
    if event is None:
        print(f"不认识这个词：{word}")
        print()
        usage()
        return 2

    # 说一句自定义的话：pet.bat done "编译过了"
    body = {}
    if rest:
        body["text"] = " ".join(rest)
    event = LOCAL_DONE.get(event, event) if word in ("done", "完成", "ok", "failed", "报错", "error") else event

    try:
        call(f"/e/{event}", port, body)
    except Exception as err:
        return not_running(port, err)

    print(f"已经让她切到「{word}」了。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
