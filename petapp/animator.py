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

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QMovie, QPixmap

ASSET_EXTS = (".gif", ".png", ".webp")
SKIN_DEFAULT = "default"
SKIN_ROOT = "root"
SKINS_SUBDIR = "skins"
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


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


def list_skins(asset_dir, default_dir=None):
    """枚举当前全部可用皮肤：内置默认 + 根目录兼容皮肤（若有）+ assets/skins/*。"""
    default_dir = default_dir or os.path.join(asset_dir, "default")
    skins = [{
        "id": SKIN_DEFAULT,
        "label": "内置默认（原创像素）",
        "dir": default_dir,
        "builtin": True,
        "count": len(_list_asset_files(default_dir)),
    }]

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
    if sid == SKIN_ROOT:
        return asset_dir if _list_asset_files(asset_dir) else default_dir
    if sid.startswith(f"{SKINS_SUBDIR}/"):
        name = sanitize_skin_name(sid[len(SKINS_SUBDIR) + 1:])
        if name:
            cand = os.path.join(asset_dir, SKINS_SUBDIR, name)
            if _list_asset_files(cand):
                return cand
    return default_dir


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
        return self.active_skin_id() != SKIN_DEFAULT or bool(_list_asset_files(self.asset_dir))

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
