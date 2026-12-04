# -*- coding: utf-8 -*-
"""解码、缩放并复用角色 GIF 动画，支持多套皮肤随时切换。

皮肤目录约定：
- assets/default/        : 内置原创 16-bit 像素默认角色（skin_id = "default"）
- assets/skins/<名字>/    : 用户保存的多套独立皮肤（skin_id = "skins/<名字>"）
- assets/*.gif           : 兼容旧版直接放在根目录的自定义素材（skin_id = "root"）

特性：
1. 任意皮肤哪怕只放 1 张 GIF 也能跑，缺失动作自动回退到同皮肤的 06_idle.gif 或首张可用图，不会串皮肤；
2. 支持像素锐利缩放（Qt.FastTransformation 邻近插值）与热重载 reload()；
3. 提供 release() 主动释放 QMovie 句柄，避免 Windows 上修改/删除 GIF 触发文件占用错误。
"""

import os
import re
import shutil

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QMovie, QPixmap

ASSET_EXTS = (".gif", ".png", ".webp")
SKIN_DEFAULT = "default"
SKIN_ROOT = "root"
SKINS_SUBDIR = "skins"
PRESETS_SUBDIR = "presets"
PRESET_PREFIX = "preset/"
BUILTIN_PRESETS = (
    ("cat", "像素橘猫"),
    ("bot", "赛博小机"),
)
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')

# 9 个核心动作槽位（用于设置页可视化 3×3 网格直接点图替换）
SKIN_SLOTS = (
    ("06_idle.gif",       "待机",   "平时站着待机"),
    ("03_happy.gif",      "干活",   "写代码 · 跑命令 · 开心打招呼"),
    ("07_shy.gif",        "思考",   "思考 · 看代码 · 查资料"),
    ("05_surprised.gif",  "等确认", "等你点允许 · 提醒弹窗"),
    ("02_smug.gif",       "完成",   "任务完成 · 被摸头"),
    ("01_dizzy.gif",      "报错",   "报错 · 被拎着 · 摔倒"),
    ("04_smile.gif",      "打盹",   "睡觉 · 休息中"),
    ("08_walk_right.gif", "向右走", "向右移动"),
    ("09_walk_left.gif",  "向左走", "向左移动"),
)


def _list_asset_files(folder):
    if not folder or not os.path.isdir(folder):
        return []
    return sorted(
        f for f in os.listdir(folder)
        if os.path.isfile(os.path.join(folder, f)) and f.lower().endswith(ASSET_EXTS)
    )


def sanitize_skin_name(name):
    """清理皮肤名，防止路径穿越或 Windows 非法文件名字符。"""
    cleaned = _BAD_CHARS.sub("_", str(name or "").strip()).strip(". ")
    if not cleaned or cleaned in (".", ".."):
        return ""
    return cleaned[:48]


def unique_skin_name(asset_dir, base="我的皮肤"):
    """生成一个不与现有皮肤重名的安全目录名。"""
    stem = sanitize_skin_name(base) or "我的皮肤"
    skins_root = os.path.join(asset_dir, SKINS_SUBDIR)
    if not os.path.exists(os.path.join(skins_root, stem)):
        return stem
    idx = 2
    while os.path.exists(os.path.join(skins_root, f"{stem}{idx}")):
        idx += 1
    return f"{stem}{idx}"


def clone_skin(asset_dir, src_dir, new_name):
    """把现有皮肤目录复制为新皮肤 assets/skins/<new_name>/，返回 skin_id。"""
    name = sanitize_skin_name(new_name)
    if not name:
        raise ValueError("皮肤名不能为空")
    dst_dir = os.path.join(asset_dir, SKINS_SUBDIR, name)
    os.makedirs(dst_dir, exist_ok=True)
    for fname in _list_asset_files(src_dir):
        src_f = os.path.join(src_dir, fname)
        dst_f = os.path.join(dst_dir, fname)
        if os.path.normcase(os.path.abspath(src_f)) != os.path.normcase(os.path.abspath(dst_f)):
            shutil.copy2(src_f, dst_f)
    return f"{SKINS_SUBDIR}/{name}"


def rename_skin(asset_dir, skin_id, new_name):
    """重命名自定义皮肤 assets/skins/<old>/ -> assets/skins/<new>/，返回新的 skin_id。"""
    sid = str(skin_id or "")
    if not sid.startswith(f"{SKINS_SUBDIR}/"):
        raise ValueError("内置皮肤请先另存或直接改图，再改名")
    old_name = sanitize_skin_name(sid[len(SKINS_SUBDIR) + 1:])
    target_name = sanitize_skin_name(new_name)
    if not target_name:
        raise ValueError("皮肤名不能为空")
    if target_name == old_name:
        return sid
    skins_root = os.path.join(asset_dir, SKINS_SUBDIR)
    old_dir = os.path.join(skins_root, old_name)
    new_dir = os.path.join(skins_root, target_name)
    if not os.path.isdir(old_dir):
        raise FileNotFoundError("找不到要改名的皮肤目录")
    if os.path.exists(new_dir):
        raise FileExistsError(f"已存在同名皮肤「{target_name}」")
    os.rename(old_dir, new_dir)
    return f"{SKINS_SUBDIR}/{target_name}"


def replace_skin_slot(target_dir, slot_filename, src_path):
    """把任意 GIF/PNG/WebP/JPG/BMP 图片写入指定动作槽位（统一输出为标准 slot_filename）。"""
    valid_slots = {s[0] for s in SKIN_SLOTS}
    if slot_filename not in valid_slots:
        raise ValueError(f"未知动作槽位：{slot_filename}")
    if not src_path or not os.path.isfile(src_path):
        raise FileNotFoundError("找不到所选图片")
    os.makedirs(target_dir, exist_ok=True)
    dst = os.path.join(target_dir, slot_filename)
    if os.path.normcase(os.path.abspath(src_path)) == os.path.normcase(os.path.abspath(dst)):
        return dst
    if src_path.lower().endswith(".gif"):
        shutil.copy2(src_path, dst)
        return dst
    from . import sprite_slicer
    img = sprite_slicer.load_rgba(src_path)
    # 若原图尺寸过大，按比例缩放到 240px 内，既清晰又秒出 GIF
    max_side = max(img.width, img.height)
    if max_side > 240:
        scale = 240.0 / max_side
        img = img.resize_nearest(max(1, int(round(img.width * scale))),
                                 max(1, int(round(img.height * scale))))
    sprite_slicer.save_animated_gif([img], 250, dst)
    return dst


def _presets_root(asset_dir, default_dir=None):
    cand = os.path.join(asset_dir, PRESETS_SUBDIR)
    if os.path.isdir(cand):
        return cand
    if default_dir:
        alt = os.path.join(os.path.dirname(os.path.abspath(default_dir)), PRESETS_SUBDIR)
        if os.path.isdir(alt):
            return alt
    return cand


def list_skins(asset_dir, default_dir=None):
    """枚举当前全部可用皮肤：Hanaki（内置默认）+ 内置像素预设 + 根目录兼容皮肤（若有）+ assets/skins/*。"""
    default_dir = default_dir or os.path.join(asset_dir, "default")
    skins = [{
        "id": SKIN_DEFAULT,
        "label": "Hanaki",
        "dir": default_dir,
        "builtin": True,
        "count": len(_list_asset_files(default_dir)),
    }]

    presets_root = _presets_root(asset_dir, default_dir)
    if os.path.isdir(presets_root):
        label_map = dict(BUILTIN_PRESETS)
        known_ids = [pid for pid, _ in BUILTIN_PRESETS]
        extra_ids = [
            e for e in sorted(os.listdir(presets_root))
            if e not in label_map and os.path.isdir(os.path.join(presets_root, e))
        ]
        for pid in known_ids + extra_ids:
            pdir = os.path.join(presets_root, pid)
            files = _list_asset_files(pdir)
            if not files:
                continue
            skins.append({
                "id": f"{PRESET_PREFIX}{pid}",
                "label": label_map.get(pid, pid),
                "dir": pdir,
                "builtin": True,
                "count": len(files),
            })

    root_files = _list_asset_files(asset_dir)
    if root_files:
        skins.append({
            "id": SKIN_ROOT,
            "label": "自定义（assets 根目录）",
            "dir": asset_dir,
            "builtin": False,
            "count": len(root_files),
        })

    skins_root = os.path.join(asset_dir, SKINS_SUBDIR)
    if os.path.isdir(skins_root):
        for entry in sorted(os.listdir(skins_root)):
            full = os.path.join(skins_root, entry)
            if not os.path.isdir(full):
                continue
            files = _list_asset_files(full)
            if not files:
                continue
            skins.append({
                "id": f"{SKINS_SUBDIR}/{entry}",
                "label": entry,
                "dir": full,
                "builtin": False,
                "count": len(files),
            })
    return skins


def skin_dir_for(skin_id, asset_dir, default_dir=None):
    """把 skin_id 解析为真实目录；无效或已删除的皮肤自动回退到内置默认目录。"""
    default_dir = default_dir or os.path.join(asset_dir, "default")
    sid = str(skin_id or SKIN_DEFAULT)
    if sid == SKIN_DEFAULT:
        return default_dir
    if sid.startswith(PRESET_PREFIX):
        pid = sanitize_skin_name(sid[len(PRESET_PREFIX):])
        if pid:
            cand = os.path.join(_presets_root(asset_dir, default_dir), pid)
            if _list_asset_files(cand):
                return cand
        return default_dir
    if sid == SKIN_ROOT:
        return asset_dir if _list_asset_files(asset_dir) else default_dir
    if sid.startswith(f"{SKINS_SUBDIR}/"):
        name = sanitize_skin_name(sid[len(SKINS_SUBDIR) + 1:])
        if name:
            cand = os.path.join(asset_dir, SKINS_SUBDIR, name)
            if _list_asset_files(cand):
                return cand
    return default_dir


SKIN_PKG_EXTS = (".petpkg", ".zip")


def _safe_zip_member(name):
    import posixpath
    if not name or "\\" in name or name.startswith("/") or name.startswith("~"):
        return False
    if ":" in name.split("/")[0]:
        return False
    norm = posixpath.normpath(name)
    if norm in (".", "..") or norm.startswith("../") or norm.startswith("/"):
        return False
    return True


def export_skin_package(skin_id, dest_path, asset_dir, default_dir=None, author=""):
    """将指定皮肤（支持内置 Hanaki、预设或自定义皮肤）打包为可分享的 .petpkg / .zip 皮肤包。"""
    import json
    import time
    import zipfile
    from .common import APP_VERSION

    src_dir = skin_dir_for(skin_id, asset_dir, default_dir)
    files = _list_asset_files(src_dir)
    if not files:
        raise FileNotFoundError("当前皮肤目录中没有可导出的动作素材")

    skins = {s["id"]: s for s in list_skins(asset_dir, default_dir)}
    meta = skins.get(skin_id, {})
    label = str(meta.get("label") or os.path.basename(src_dir) or "Hanaki").strip()

    dest_path = os.path.abspath(str(dest_path))
    os.makedirs(os.path.dirname(dest_path) or ".", exist_ok=True)
    manifest = {
        "app": "claude-pet",
        "format": "skin-pack-v1",
        "pet_version": APP_VERSION,
        "name": label,
        "author": str(author or "").strip(),
        "created_at": int(time.time()),
        "files": files,
    }
    with zipfile.ZipFile(dest_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("skin.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        for fname in files:
            zf.write(os.path.join(src_dir, fname), fname)
    return manifest


def import_skin_package(pkg_path, asset_dir, preferred_name=""):
    """安全校验并导入 .petpkg / .zip 皮肤包到 assets/skins/<name>/，返回 skin_id 与清单。"""
    import json
    import zipfile

    if not pkg_path or not os.path.isfile(pkg_path):
        raise FileNotFoundError("找不到皮肤包文件")

    manifest = {}
    asset_entries = []
    with zipfile.ZipFile(pkg_path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            raw_name = info.filename.replace("\\", "/")
            if not _safe_zip_member(raw_name):
                raise ValueError(f"皮肤包包含不安全路径：{info.filename}")
            base = os.path.basename(raw_name)
            low = base.lower()
            if low == "skin.json":
                try:
                    parsed = json.loads(zf.read(info).decode("utf-8", "ignore"))
                    if isinstance(parsed, dict):
                        manifest = parsed
                except ValueError:
                    manifest = {}
            elif low.endswith(ASSET_EXTS) and not base.startswith("."):
                asset_entries.append((info, base))

        if not asset_entries:
            raise ValueError("压缩包内未找到可用的 .gif / .png / .webp 动作素材")

        raw_title = preferred_name or manifest.get("name") or os.path.splitext(os.path.basename(pkg_path))[0]
        skin_name = unique_skin_name(asset_dir, raw_title)
        dst_dir = os.path.join(asset_dir, SKINS_SUBDIR, skin_name)
        os.makedirs(dst_dir, exist_ok=True)
        written = 0
        seen = set()
        for info, base in asset_entries:
            safe_base = sanitize_skin_name(os.path.splitext(base)[0]) + os.path.splitext(base)[1].lower()
            if not safe_base or safe_base in seen:
                continue
            seen.add(safe_base)
            with open(os.path.join(dst_dir, safe_base), "wb") as out:
                out.write(zf.read(info))
            written += 1

    return {
        "skin_id": f"{SKINS_SUBDIR}/{skin_name}",
        "name": skin_name,
        "files": written,
        "manifest": manifest,
    }


class Animator:
    def __init__(self, asset_dir, fallback_dir=None, pixel_sharp=True, skin=None):
        self.asset_dir = asset_dir
        self.fallback_dir = fallback_dir if fallback_dir is not None else os.path.join(asset_dir, "default")
        self.pixel_sharp = bool(pixel_sharp)
        self._movies = {}       # gif 文件名 -> QMovie
        self._sizes = {}        # gif 文件名 -> 原始尺寸
        self._scaled_cache = {} # (cacheKey, w, h) -> QPixmap
        self.current = None
        self.current_file = None
        self.scale = 1.0
        # 未指定 skin 时保持兼容：根目录有自定义素材则用 root，否则用 default
        if skin is None:
            self.skin = SKIN_ROOT if _list_asset_files(self.asset_dir) else SKIN_DEFAULT
        else:
            self.skin = str(skin or SKIN_DEFAULT)
        self._active_dir = self.fallback_dir
        self._active_files = []
        self._scan_active()

    # ------------------------------------------------------------------
    def _scan_active(self):
        self._active_dir = skin_dir_for(self.skin, self.asset_dir, self.fallback_dir)
        self._active_files = _list_asset_files(self._active_dir)
        if not self._active_files and self._active_dir != self.fallback_dir:
            self._active_dir = self.fallback_dir
            self._active_files = _list_asset_files(self.fallback_dir)

    def available_skins(self):
        return list_skins(self.asset_dir, self.fallback_dir)

    def active_skin_id(self):
        """返回当前实际生效的 skin_id（若原配置皮肤已被删，返回 default）。"""
        valid = {s["id"] for s in self.available_skins()}
        return self.skin if self.skin in valid else SKIN_DEFAULT

    def active_skin_dir(self):
        return self._active_dir

    def has_custom_assets(self):
        """当前是否在用非内置皮肤，或 assets/ 根目录存在自定义素材。"""
        active = self.active_skin_id()
        is_builtin = active == SKIN_DEFAULT or active.startswith(PRESET_PREFIX)
        return (not is_builtin) or bool(_list_asset_files(self.asset_dir))

    def resolve_path(self, filename):
        """在当前选中皮肤目录内解析动作文件；缺失动作回退到同皮肤的待机图，绝不混入另一套角色。"""
        if self._active_files:
            direct = os.path.join(self._active_dir, filename)
            if os.path.isfile(direct):
                return direct
            for cand in ("06_idle.gif", self._active_files[0]):
                fb = os.path.join(self._active_dir, cand)
                if os.path.isfile(fb):
                    return fb
        if self.fallback_dir and os.path.isdir(self.fallback_dir):
            direct = os.path.join(self.fallback_dir, filename)
            if os.path.isfile(direct):
                return direct
            fb = os.path.join(self.fallback_dir, "06_idle.gif")
            if os.path.isfile(fb):
                return fb
        return None

    # ------------------------------------------------------------------
    def _get_movie(self, filename):
        movie = self._movies.get(filename)
        if movie is not None:
            return movie

        path = self.resolve_path(filename)
        if not path:
            return None

        movie = QMovie(path)
        movie.setCacheMode(QMovie.CacheNone)
        if not movie.isValid():
            return None

        movie.jumpToFrame(0)
        size = movie.currentImage().size()
        if size.isEmpty():
            size = QSize(256, 256)
        self._sizes[filename] = size
        self._apply_scale(movie, size)
        self._movies[filename] = movie
        return movie

    def _apply_scale(self, movie, base_size):
        if self.pixel_sharp:
            # 像素锐利模式：保持原生分辨率解码，取帧时按 FastTransformation 邻近缩放，避免 QMovie 内部双线性发糊
            movie.setScaledSize(QSize())
        else:
            w = max(1, int(base_size.width() * self.scale))
            h = max(1, int(base_size.height() * self.scale))
            movie.setScaledSize(QSize(w, h))

    # ------------------------------------------------------------------
    def play(self, filename):
        """切到某个 gif。同一个就不动。"""
        if filename == self.current_file and self.current is not None:
            return True

        movie = self._get_movie(filename)
        if movie is None:
            return False

        if self.current is not None:
            self.current.stop()

        self.current = movie
        self.current_file = filename
        movie.stop()          # 回到第一帧
        movie.start()
        return True

    def set_scale(self, scale):
        self.scale = float(scale)
        self._scaled_cache.clear()
        for name, movie in self._movies.items():
            self._apply_scale(movie, self._sizes[name])

    def set_pixel_sharp(self, enabled):
        enabled = bool(enabled)
        if enabled == self.pixel_sharp:
            return
        self.pixel_sharp = enabled
        self._scaled_cache.clear()
        for name, movie in self._movies.items():
            self._apply_scale(movie, self._sizes[name])

    def set_skin(self, skin_id, filenames=None):
        self.skin = str(skin_id or SKIN_DEFAULT)
        self.reload(filenames=filenames)

    def release(self):
        """停止并释放所有 QMovie 文件句柄（Windows 上覆盖或移动 assets/*.gif 前必须先释放）。"""
        for movie in self._movies.values():
            try:
                movie.stop()
                movie.setFileName("")
                movie.deleteLater()
            except Exception:
                pass
        self._movies.clear()
        self._sizes.clear()
        self._scaled_cache.clear()
        self.current = None
        self.current_file = None

    def reload(self, filenames=None):
        """清空缓存并重新扫描当前皮肤目录，实现无重启换皮。"""
        cur = self.current_file
        self.release()
        self._scan_active()
        if filenames:
            self.preload_all(filenames)
        if cur:
            self.play(cur)

    def base_size(self, filename=None):
        filename = filename or self.current_file
        return self._sizes.get(filename, QSize(256, 256))

    def frame(self):
        if self.current is None:
            return QPixmap()
        pix = self.current.currentPixmap()
        if pix.isNull() or not self.pixel_sharp:
            return pix
        base = self.base_size()
        tw = max(1, int(base.width() * self.scale))
        th = max(1, int(base.height() * self.scale))
        if pix.width() == tw and pix.height() == th:
            return pix
        key = (pix.cacheKey(), tw, th)
        cached = self._scaled_cache.get(key)
        if cached is not None:
            return cached
        scaled = pix.scaled(tw, th, Qt.IgnoreAspectRatio, Qt.FastTransformation)
        if len(self._scaled_cache) > 64:
            self._scaled_cache.clear()
        self._scaled_cache[key] = scaled
        return scaled

    def frame_size(self):
        pix = self.frame()
        if pix.isNull():
            size = self.base_size()
            return QSize(int(size.width() * self.scale), int(size.height() * self.scale))
        return pix.size()

    def preload_all(self, filenames):
        for name in filenames:
            self._get_movie(name)
