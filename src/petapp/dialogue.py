# -*- coding: utf-8 -*-
"""桌宠台词性格包与定时静音时段（Quiet Hours）。

内置 3 套即选即用的台词性格（默认元气 / 傲娇模式 / 极简播报），并支持导入/导出自定义 JSON 台词包。
"""

import json
import os
import time

from .common import data_path, load_json, save_json

CUSTOM_DIALOGUE_FILE = data_path("dialogue_custom.json")

BUILTIN_PACKS = (
    ("default", "默认元气 (Hanaki)"),
    ("tsundere", "傲娇模式"),
    ("minimal", "极简播报"),
    ("custom", "自定义 JSON"),
)

PACK_LINES = {
    "tsundere": {
        "session_start": "哼，终于肯开工了？",
        "session_end": "走吧走吧，才没有舍不得你",
        "prompt": "啰嗦…我这就帮你想办法",
        "thinking": "别催，本小姐在认真想！",
        "tool_edit": "啧，帮你把代码改好啦",
        "working": "在帮你写代码呢，别打扰",
        "tool_bash": "命令我来跑，出事可不赖我",
        "running": "跑命令中，老实等着",
        "tool_read": "哼，让我瞧瞧你写了什么",
        "reading": "在帮你翻代码啦",
        "tool_web": "🌐 勉为其难帮你查一下",
        "web": "🌐 查资料中，稍等",
        "tool_agent": "🤝 喊了个帮手，省得累着我",
        "agent": "🤝 小弟在干活呢",
        "waiting": "喂！快点允许啦！",
        "waiting_nudge": "还在发呆吗？快点允许！",
        "question": "喂，Claude 有问题问你呢",
        "plan_review": "计划写好了，快给本小姐过目",
        "done": "搞定！夸我一句不过分吧？",
        "tool_failed": "呜…报错了，才不是我的错！",
        "failed": "报错啦，快来看看！",
        "patted": "干、干嘛突然摸头啦！",
        "wave": "干嘛叫我，在呢~",
        "held": "快放我下来！晕死啦！",
        "landed": "好痛…你轻点啊！",
        "stretch": "坐这么久不怕腰疼吗？起来走两步！",
        "late": "这么晚还不睡，明天别喊困！",
        "back": "哼，总算知道回来了",
        "focus": "进入专注模式，谁都别偷懒",
        "rest": "好吧，准你休息一会儿",
        "cmd_start": "命令跑起来了",
        "cmd_done": "命令跑完咯",
        "cmd_failed": "命令挂了，快修！",
    },
    "minimal": {
        "session_start": "会话已开始",
        "session_end": "会话结束",
        "prompt": "思考中…",
        "thinking": "思考中…",
        "tool_edit": "编辑文件",
        "working": "处理中",
        "tool_bash": "运行命令",
        "running": "运行命令",
        "tool_read": "读取代码",
        "reading": "读取代码",
        "tool_web": "检索资料",
        "web": "检索资料",
        "tool_agent": "子任务运行",
        "agent": "子任务运行",
        "waiting": "等待确认",
        "waiting_nudge": "等待确认",
        "question": "待回复问题",
        "plan_review": "待审批计划",
        "done": "已完成",
        "tool_failed": "执行出错",
        "failed": "执行出错",
        "patted": "✓",
        "wave": "在线",
        "held": "移动中",
        "landed": "就位",
        "stretch": "久坐提醒：休息一下",
        "late": "夜深了，注意休息",
        "back": "欢迎回来",
        "focus": "专注模式开启",
        "rest": "休息模式",
        "cmd_start": "命令运行中",
        "cmd_done": "命令完成",
        "cmd_failed": "命令失败",
    },
}

_CUSTOM_CACHE = {"path": "", "mtime": -1.0, "lines": {}}


def _extract_lines(raw):
    if not isinstance(raw, dict):
        return {}
    src = raw.get("lines") if isinstance(raw.get("lines"), dict) else raw
    out = {}
    for k, v in src.items():
        if isinstance(k, str) and isinstance(v, str) and v.strip():
            out[k.strip()] = v.strip()[:80]
    return out


def load_custom_pack(path=None):
    """读取用户自定义台词包 JSON（带 mtime 缓存）。"""
    target = str(path or CUSTOM_DIALOGUE_FILE)
    if not os.path.isfile(target):
        return {}
    try:
        mt = os.path.getmtime(target)
    except OSError:
        return {}
    if _CUSTOM_CACHE["path"] == target and _CUSTOM_CACHE["mtime"] == mt:
        return dict(_CUSTOM_CACHE["lines"])
    raw = load_json(target, {})
    lines = _extract_lines(raw)
    _CUSTOM_CACHE.update({"path": target, "mtime": mt, "lines": lines})
    return dict(lines)


def save_custom_pack(data, path=None):
    """校验并保存自定义台词包 JSON，返回有效台词条数。"""
    target = str(path or CUSTOM_DIALOGUE_FILE)
    lines = _extract_lines(data)
    if not lines:
        raise ValueError("台词包中未找到有效的键值对（示例：{\"done\": \"搞定啦\"}）")
    name = str(data.get("name") or "我的自定义台词").strip()[:32] if isinstance(data, dict) else "我的自定义台词"
    payload = {
        "name": name,
        "updated_at": int(time.time()),
        "lines": lines,
    }
    save_json(target, payload)
    _CUSTOM_CACHE["mtime"] = -1.0
    return len(lines)


def export_dialogue_template(dest_path):
    """导出一个可直接编辑再导入的台词包 JSON 模板。"""
    template = {
        "name": "我的自定义台词",
        "description": "修改下方任意台词后，在设置 → 提醒与热键 → 导入 JSON 台词包 即可生效",
        "lines": {
            "session_start": "开工咯~",
            "prompt": "收到，我看看",
            "thinking": "在认真思考…",
            "tool_edit": "正在改代码",
            "tool_bash": "在跑命令",
            "reading": "翻代码中",
            "web": "🌐 查一下资料",
            "waiting": "等你点允许！",
            "done": "搞定啦 ✨",
            "failed": "呃…报错了",
            "patted": "嘿嘿~",
            "stretch": "坐了快一小时啦，起来走两步吧",
            "late": "很晚啦，早点休息哦",
        },
    }
    save_json(dest_path, template)
    return os.path.abspath(str(dest_path))


def resolve_bubble(pack_id, event_name="", state_name="", default_bubble=None, custom_path=None):
    """按当前台词包解析事件或状态的气泡文案；default 包严格保留原有文案。"""
    pid = str(pack_id or "default").strip().lower()
    if pid in ("", "default"):
        return default_bubble
    if pid == "custom":
        lines = load_custom_pack(custom_path)
    else:
        lines = PACK_LINES.get(pid, {})
    if not lines:
        return default_bubble
    if event_name and event_name in lines:
        return lines[event_name]
    if state_name and state_name in lines:
        return lines[state_name]
    return default_bubble


def is_in_quiet_hours(hour=None, enabled=True, start_hour=23, end_hour=8):
    """判断给定小时（0-23）是否落在定时静音时段内，支持跨午夜区间（如 23 -> 8）。"""
    if not enabled:
        return False
    h = time.localtime().tm_hour if hour is None else int(hour) % 24
    s = int(start_hour) % 24
    e = int(end_hour) % 24
    if s == e:
        return False
    if s < e:
        return s <= h < e
    return h >= s or h < e
