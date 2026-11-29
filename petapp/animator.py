# -*- coding: utf-8 -*-
"""解码、缩放并复用角色 GIF 动画。

支持三层素材加载策略：
1. 若 assets/ 根目录放了用户自定义 GIF：优先读取对应文件名，缺失动作自动回退到用户的
   06_idle.gif（或第一张可用 GIF），放 1 张图也能正常跑，不会混入另一套角色；
2. 若 assets/ 根目录没有自定义 GIF：自动加载内置原创默认角色（assets/default/）；
3. 支持像素锐利缩放（Qt.FastTransformation 邻近插值）与热重载 reload()。
"""

import os

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QMovie, QPixmap

ASSET_EXTS = (".gif", ".png", ".webp")


class Animator:
    def __init__(self, asset_dir, fallback_dir=None, pixel_sharp=True):
        self.asset_dir = asset_dir
        self.fallback_dir = fallback_dir if fallback_dir is not None else os.path.join(asset_dir, "default")
        self.pixel_sharp = bool(pixel_sharp)
        self._movies = {}       # gif 文件名 -> QMovie
        self._sizes = {}        # gif 文件名 -> 原始尺寸
        self._scaled_cache = {} # (cacheKey, w, h, sharp) -> QPixmap
        self.current = None
        self.current_file = None
        self.scale = 1.0
        self._user_files = []
        self._scan_user_files()

    # ------------------------------------------------------------------
    def _scan_user_files(self):
        if os.path.isdir(self.asset_dir):
            self._user_files = sorted(
                f for f in os.listdir(self.asset_dir)
                if os.path.isfile(os.path.join(self.asset_dir, f))
                and f.lower().endswith(ASSET_EXTS)
            )
        else:
            self._user_files = []

    def has_custom_assets(self):
        """assets/ 根目录是否有用户自定义素材（覆盖内置默认角色）。"""
        return bool(self._user_files)

    def resolve_path(self, filename):
        """按「用户自定义 → 用户待机兜底 → 内置默认角色」顺序解析文件路径。"""
        if self._user_files:
            direct = os.path.join(self.asset_dir, filename)
            if os.path.isfile(direct):
                return direct
            for cand in ("06_idle.gif", self._user_files[0]):
                fb = os.path.join(self.asset_dir, cand)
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
        """清空缓存并重新扫描 assets/ 与 assets/default/，实现无重启换皮。"""
        cur = self.current_file
        self.release()
        self._scan_user_files()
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
