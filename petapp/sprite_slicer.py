# -*- coding: utf-8 -*-
"""AI 像素风精灵表切图、去纯色背景并导出透明动画 GIF。

支持两种运行方式（零额外依赖）：
- 优先使用 PySide6.QtGui.QImage 读图，并用内置纯 Python GIF89a 编码器写出透明动图；
- 若环境装有 Pillow（开发/测试环境），也可直接配合调用。

常见用法：
    1. 将 AI 生成的 3x3 像素九宫格精灵表一键切成 assets/01_dizzy.gif ~ 09_walk_left.gif；
    2. 将 1x4 走路精灵条切成 08_walk_right.gif（并自动镜像生成 09_walk_left.gif）；
    3. 支持通过命令行 `pet.bat slice <图片路径>` 或右键菜单「从 AI 精灵表导入…」调用。
"""

import collections
import os
import struct

DEFAULT_GIF_NAMES = [
    "01_dizzy.gif",
    "02_smug.gif",
    "03_happy.gif",
    "04_smile.gif",
    "05_surprised.gif",
    "06_idle.gif",
    "07_shy.gif",
    "08_walk_right.gif",
    "09_walk_left.gif",
]

# 每个静态表情默认附带的像素微动偏移（单位：逻辑像素格，1 格 = out_size // grid）
_ANIM_PATTERNS = {
    "01_dizzy.gif":     ([(0, 0), (-1, 0), (0, -1), (1, 0)], 150),
    "02_smug.gif":      ([(0, 0), (0, -1), (0, 0), (0, 0)], 240),
    "03_happy.gif":     ([(0, 0), (0, -2), (0, 0), (0, -1)], 170),
    "04_smile.gif":     ([(0, 0), (0, 0), (0, 1), (0, 0)], 380),
    "05_surprised.gif": ([(0, 0), (0, -3), (0, -1), (0, 0)], 160),
    "06_idle.gif":      ([(0, 0), (0, 0), (0, -1), (0, 0)], 360),
    "07_shy.gif":       ([(0, 0), (-1, 0), (0, 0), (0, 0)], 320),
    "08_walk_right.gif": ([(0, 0), (0, -2), (0, 0), (0, -1)], 160),
    "09_walk_left.gif":  ([(0, 0), (0, -2), (0, 0), (0, -1)], 160),
}


# ---------------------------------------------------------------------------
# 轻量 RGBA 图像容器（不强依赖 Pillow）
# ---------------------------------------------------------------------------

class RgbaImage:
    __slots__ = ("width", "height", "data")

    def __init__(self, width, height, data=None):
        self.width = int(width)
        self.height = int(height)
        if data is None:
            self.data = bytearray(self.width * self.height * 4)
        else:
            self.data = bytearray(data)

    def copy(self):
        return RgbaImage(self.width, self.height, self.data)

    def crop(self, x0, y0, x1, y1):
        x0 = max(0, min(self.width, int(x0)))
        y0 = max(0, min(self.height, int(y0)))
        x1 = max(x0, min(self.width, int(x1)))
        y1 = max(y0, min(self.height, int(y1)))
        nw, nh = x1 - x0, y1 - y0
        out = bytearray(nw * nh * 4)
        src = self.data
        row_bytes = nw * 4
        for y in range(nh):
            si = ((y0 + y) * self.width + x0) * 4
            di = y * row_bytes
            out[di:di + row_bytes] = src[si:si + row_bytes]
        return RgbaImage(nw, nh, out)

    def flip_horizontal(self):
        w, h = self.width, self.height
        src = self.data
        out = bytearray(len(src))
        for y in range(h):
            row_off = y * w * 4
            for x in range(w):
                si = row_off + x * 4
                di = row_off + (w - 1 - x) * 4
                out[di:di + 4] = src[si:si + 4]
        return RgbaImage(w, h, out)

    def resize_nearest(self, nw, nh):
        nw, nh = max(1, int(nw)), max(1, int(nh))
        sw, sh = self.width, self.height
        src = self.data
        out = bytearray(nw * nh * 4)
        xs = [min(sw - 1, (x * sw) // nw) for x in range(nw)]
        for y in range(nh):
            sy = min(sh - 1, (y * sh) // nh)
            srow = sy * sw * 4
            drow = y * nw * 4
            for x, sx in enumerate(xs):
                si = srow + sx * 4
                di = drow + x * 4
                out[di:di + 4] = src[si:si + 4]
        return RgbaImage(nw, nh, out)

    def paste(self, child, ox, oy):
        """将 child 覆盖贴到当前画布上（忽略全透明像素）。"""
        cw, ch = child.width, child.height
        w, h = self.width, self.height
        src, dst = child.data, self.data
        for y in range(ch):
            dy = oy + y
            if dy < 0 or dy >= h:
                continue
            for x in range(cw):
                dx = ox + x
                if dx < 0 or dx >= w:
                    continue
                si = (y * cw + x) * 4
                if src[si + 3] == 0:
                    continue
                di = (dy * w + dx) * 4
                dst[di:di + 4] = src[si:si + 4]


def load_rgba(path):
    """读取 PNG/JPG/WebP/BMP 等图片为 RgbaImage（优先 Pillow，否则 PySide6.QtGui.QImage）。"""
    try:
        from PIL import Image
        im = Image.open(path).convert("RGBA")
        return RgbaImage(im.width, im.height, im.tobytes())
    except ImportError:
        pass

    from PySide6.QtGui import QImage
    qimg = QImage(path)
    if qimg.isNull():
        raise ValueError(f"无法读取图片：{path}")
    qimg = qimg.convertToFormat(QImage.Format_RGBA8888)
    w, h = qimg.width(), qimg.height()
    bpl = qimg.bytesPerLine()
    raw = bytes(qimg.constBits())
    if bpl == w * 4:
        return RgbaImage(w, h, raw[:w * h * 4])
    buf = bytearray(w * h * 4)
    for y in range(h):
        buf[y * w * 4:(y + 1) * w * 4] = raw[y * bpl:y * bpl + w * 4]
    return RgbaImage(w, h, buf)


# ---------------------------------------------------------------------------
# 智能抠除纯色背景 + 去除边缘色溢
# ---------------------------------------------------------------------------

def _is_bg_pixel(r, g, b, a, bg_r, bg_g, bg_b, green_screen, tol_sq):
    if a < 16:
        return True
    dr = r - bg_r
    dg = g - bg_g
    db = b - bg_b
    if dr * dr + dg * dg + db * db <= tol_sq:
        return True
    if green_screen and g >= 110 and (g - max(r, b)) >= 45:
        return True
    return False


def remove_chroma_bg(img, tol=78, defringe=True):
    """从图像四边做洪泛填充抠除纯色背景（支持绿幕/品红/任意纯色底），并清理 1px 色溢。"""
    out = img.copy()
    w, h = out.width, out.height
    if w == 0 or h == 0:
        return out
    data = out.data

    # 采样四角颜色取中位数作为底色
    corners = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]
    rs, gs, bs, alphas = [], [], [], []
    for cx, cy in corners:
        i = (cy * w + cx) * 4
        rs.append(data[i])
        gs.append(data[i + 1])
        bs.append(data[i + 2])
        alphas.append(data[i + 3])

    # 如果本来就是透明底图，直接返回
    if sum(1 for a in alphas if a < 20) >= 3:
        return out

    rs.sort(); gs.sort(); bs.sort()
    bg_r, bg_g, bg_b = rs[1], gs[1], bs[1]
    green_screen = (bg_g >= 150 and (bg_g - max(bg_r, bg_b)) >= 60)
    tol_sq = tol * tol

    visited = bytearray(w * h)
    q = collections.deque()

    def try_seed(x, y):
        idx = y * w + x
        if visited[idx]:
            return
        i = idx * 4
        if _is_bg_pixel(data[i], data[i + 1], data[i + 2], data[i + 3],
                         bg_r, bg_g, bg_b, green_screen, tol_sq):
            visited[idx] = 1
            q.append((x, y))

    for x in range(w):
        try_seed(x, 0)
        try_seed(x, h - 1)
    for y in range(h):
        try_seed(0, y)
        try_seed(w - 1, y)

    while q:
        x, y = q.popleft()
        i = (y * w + x) * 4
        data[i] = data[i + 1] = data[i + 2] = data[i + 3] = 0
        if x > 0:
            try_seed(x - 1, y)
        if x + 1 < w:
            try_seed(x + 1, y)
        if y > 0:
            try_seed(x, y - 1)
        if y + 1 < h:
            try_seed(x, y + 1)

    if defringe and green_screen:
        # 清理紧贴透明边缘的 1-2px JPEG 绿边残留
        for _ in range(2):
            to_clear = []
            for y in range(h):
                for x in range(w):
                    i = (y * w + x) * 4
                    if data[i + 3] == 0:
                        continue
                    # 检查四邻域是否有透明像素
                    near_trans = (
                        (x > 0 and data[i - 4 + 3] == 0)
                        or (x + 1 < w and data[i + 4 + 3] == 0)
                        or (y > 0 and data[i - w * 4 + 3] == 0)
                        or (y + 1 < h and data[i + w * 4 + 3] == 0)
                    )
                    if not near_trans:
                        continue
                    r, g, b = data[i], data[i + 1], data[i + 2]
                    if g > max(r, b) + 18:
                        to_clear.append(i)
                    elif g > max(r, b) + 6 and max(r, b) < 110:
                        # 压低深色描边上的微弱泛绿
                        data[i + 1] = max(r, b)
            for i in to_clear:
                data[i] = data[i + 1] = data[i + 2] = data[i + 3] = 0

    return out


def trim_and_clean(img, min_island_px=24):
    """移除孤立杂点（如偶发散落像素或底部多余小字），裁剪到紧凑外接框。"""
    w, h = img.width, img.height
    data = img.data
    comp_id = [-1] * (w * h)
    comps = []

    for y in range(h):
        for x in range(w):
            idx = y * w + x
            if comp_id[idx] != -1 or data[idx * 4 + 3] == 0:
                continue
            cid = len(comps)
            q = collections.deque([(x, y)])
            comp_id[idx] = cid
            count = 0
            min_x = max_x = x
            min_y = max_y = y
            while q:
                cx, cy = q.popleft()
                count += 1
                if cx < min_x: min_x = cx
                if cx > max_x: max_x = cx
                if cy < min_y: min_y = cy
                if cy > max_y: max_y = cy
                for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
                    if 0 <= nx < w and 0 <= ny < h:
                        nidx = ny * w + nx
                        if comp_id[nidx] == -1 and data[nidx * 4 + 3] > 0:
                            comp_id[nidx] = cid
                            q.append((nx, ny))
            comps.append((count, min_x, min_y, max_x, max_y))

    if not comps:
        return img.crop(0, 0, 1, 1)

    largest = max(c[0] for c in comps)
    # 保留主体及主体附近的合理装饰（如头顶星星、感叹号、Zz），过滤极小噪点
    out = img.copy()
    odata = out.data
    keep = set()
    for cid, (cnt, x0, y0, x1, y1) in enumerate(comps):
        if cnt >= min_island_px or cnt >= largest * 0.008:
            keep.add(cid)

    min_x, min_y, max_x, max_y = w, h, -1, -1
    for y in range(h):
        for x in range(w):
            idx = y * w + x
            cid = comp_id[idx]
            if cid == -1:
                continue
            if cid not in keep:
                i = idx * 4
                odata[i] = odata[i + 1] = odata[i + 2] = odata[i + 3] = 0
            else:
                if x < min_x: min_x = x
                if x > max_x: max_x = x
                if y < min_y: min_y = y
                if y > max_y: max_y = y

    if max_x < min_x:
        return img.crop(0, 0, 1, 1)
    return out.crop(min_x, min_y, max_x + 1, max_y + 1)


def normalize_sprite(img, pixel_grid=64, out_size=256, target_height_ratio=0.84,
                     baseline_pad_grid=2, offset_grid=(0, 0)):
    """将抠好的精灵规范化到统一的像素画布（底边对齐、水平居中、锐利邻近放大）。"""
    if img.width == 0 or img.height == 0:
        return RgbaImage(out_size, out_size)

    max_h = max(8, int(round(pixel_grid * target_height_ratio)))
    max_w = max(8, pixel_grid - 4)
    scale = min(max_w / img.width, max_h / img.height)
    gw = max(1, int(round(img.width * scale)))
    gh = max(1, int(round(img.height * scale)))

    # 先量化到逻辑像素格（去除 JPEG 杂色与非整数像素毛刺）
    small = img.resize_nearest(gw, gh)
    canvas = RgbaImage(pixel_grid, pixel_grid)
    ox = (pixel_grid - gw) // 2 + int(offset_grid[0])
    oy = pixel_grid - baseline_pad_grid - gh + int(offset_grid[1])
    canvas.paste(small, ox, oy)

    if out_size == pixel_grid:
        return canvas
    return canvas.resize_nearest(out_size, out_size)


# ---------------------------------------------------------------------------
# 纯 Python 透明动画 GIF89a 编码器（Pillow 可用时优先用 Pillow 加速）
# ---------------------------------------------------------------------------

def _quantize_frames(frames):
    """将一组 RgbaImage 量化到共享的 255 色全局调色板（索引 0 固定为透明色）。"""
    # 先尝试统计精确颜色，像素画通常本身 <= 255 色，完全无损！
    exact = collections.Counter()
    for fr in frames:
        d = fr.data
        for i in range(0, len(d), 4):
            if d[i + 3] >= 128:
                exact[(d[i], d[i + 1], d[i + 2])] += 1

    if len(exact) <= 255:
        colors = [c for c, _ in exact.most_common(255)]
        color_to_idx = {c: idx + 1 for idx, c in enumerate(colors)}
        pal = [(0, 0, 0)] + colors
        indexed = []
        for fr in frames:
            d = fr.data
            buf = bytearray(fr.width * fr.height)
            for p in range(fr.width * fr.height):
                i = p * 4
                if d[i + 3] >= 128:
                    buf[p] = color_to_idx[(d[i], d[i + 1], d[i + 2])]
            indexed.append(bytes(buf))
        return pal, indexed

    # 超过 255 色时用 5-bit/通道直方图聚类取最常见 255 色并映射最近色
    buckets = collections.Counter()
    for (r, g, b), cnt in exact.items():
        buckets[(r & 0xF8, g & 0xF8, b & 0xF8)] += cnt
    colors = [c for c, _ in buckets.most_common(255)]
    pal = [(0, 0, 0)] + colors
    cache = {}

    def nearest(rgb):
        idx = cache.get(rgb)
        if idx is not None:
            return idx
        r, g, b = rgb
        best_i = 1
        best_d = 1 << 30
        for ci, (cr, cg, cb) in enumerate(colors, 1):
            dd = (r - cr) ** 2 + (g - cg) ** 2 + (b - cb) ** 2
            if dd < best_d:
                best_d = dd
                best_i = ci
                if dd == 0:
                    break
        cache[rgb] = best_i
        return best_i

    indexed = []
    for fr in frames:
        d = fr.data
        buf = bytearray(fr.width * fr.height)
        for p in range(fr.width * fr.height):
            i = p * 4
            if d[i + 3] >= 128:
                buf[p] = nearest((d[i], d[i + 1], d[i + 2]))
        indexed.append(bytes(buf))
    return pal, indexed


def _lzw_encode(indices, min_code_size=8):
    """标准 GIF 可变位宽 LZW 压缩并按 <=255 字节分块。"""
    clear_code = 1 << min_code_size
    eoi_code = clear_code + 1
    code_size = min_code_size + 1
    next_code = eoi_code + 1
    table = {(i,): i for i in range(clear_code)}

    bit_buf = 0
    bit_count = 0
    raw = bytearray()

    def emit(code):
        nonlocal bit_buf, bit_count
        bit_buf |= code << bit_count
        bit_count += code_size
        while bit_count >= 8:
            raw.append(bit_buf & 0xFF)
            bit_buf >>= 8
            bit_count -= 8

    emit(clear_code)
    if indices:
        prefix = (indices[0],)
        for val in indices[1:]:
            cand = prefix + (val,)
            if cand in table:
                prefix = cand
            else:
                emit(table[prefix])
                if next_code < 4096:
                    table[cand] = next_code
                    next_code += 1
                    if next_code > (1 << code_size) and code_size < 12:
                        code_size += 1
                else:
                    emit(clear_code)
                    table = {(i,): i for i in range(clear_code)}
                    code_size = min_code_size + 1
                    next_code = eoi_code + 1
                prefix = (val,)
        emit(table[prefix])
    emit(eoi_code)
    if bit_count > 0:
        raw.append(bit_buf & 0xFF)

    out = bytearray([min_code_size])
    pos = 0
    n = len(raw)
    while pos < n:
        chunk = raw[pos:pos + 255]
        out.append(len(chunk))
        out.extend(chunk)
        pos += len(chunk)
    out.append(0)
    return bytes(out)


def save_animated_gif(frames, durations_ms, out_path):
    """将一组同尺寸 RgbaImage 保存为无限循环、透明背景（disposal=2）的 GIF89a。"""
    if not frames:
        raise ValueError("frames 不能为空")
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    if isinstance(durations_ms, (int, float)):
        durations = [int(durations_ms)] * len(frames)
    else:
        durations = [int(d) for d in durations_ms]

    try:
        from PIL import Image
        pil_frames = []
        pal_img = None
        for fr in frames:
            rgba = Image.frombytes("RGBA", (fr.width, fr.height), bytes(fr.data))
            alpha = rgba.getchannel("A")
            # 量化为最多 255 色，将索引 255 留作透明色，保持锐利无抖动
            rgb = rgba.convert("RGB")
            if pal_img is None:
                q = rgb.quantize(colors=255, method=Image.Quantize.MEDIANCUT,
                                 dither=Image.Dither.NONE)
                pal_img = q
            else:
                q = rgb.quantize(palette=pal_img, dither=Image.Dither.NONE)
            mask = Image.eval(alpha, lambda a: 255 if a < 128 else 0)
            q.paste(255, mask)
            pil_frames.append(q)
        pil_frames[0].save(
            out_path,
            save_all=True,
            append_images=pil_frames[1:],
            duration=durations,
            loop=0,
            transparency=255,
            disposal=2,
            optimize=False,
        )
        return out_path
    except ImportError:
        pass

    # 纯 Python GIF89a 兜底（无需 Pillow）
    w, h = frames[0].width, frames[0].height
    pal, indexed = _quantize_frames(frames)
    # 调色板补齐到 256 色
    while len(pal) < 256:
        pal.append((0, 0, 0))
    pal_bytes = bytearray()
    for r, g, b in pal:
        pal_bytes.extend((r, g, b))

    buf = bytearray(b"GIF89a")
    # Logical Screen Descriptor: 256 色全局调色板 (0xF7)
    buf.extend(struct.pack("<HHBBB", w, h, 0xF7, 0, 0))
    buf.extend(pal_bytes)
    # NETSCAPE2.0 无限循环扩展
    buf.extend(b"\x21\xFF\x0BNETSCAPE2.0\x03\x01\x00\x00\x00")

    for idx_data, dur_ms in zip(indexed, durations):
        delay_cs = max(2, int(round(dur_ms / 10.0)))
        # Graphic Control Extension: disposal=2 (restore bg), transparent flag=1, transparent index=0
        buf.extend(struct.pack("<BBBBHBB", 0x21, 0xF9, 4, 0x09, delay_cs, 0, 0))
        # Image Descriptor
        buf.extend(struct.pack("<BHHHHB", 0x2C, 0, 0, w, h, 0))
        buf.extend(_lzw_encode(idx_data, min_code_size=8))

    buf.append(0x3B)
    with open(out_path, "wb") as fh:
        fh.write(buf)
    return out_path


# ---------------------------------------------------------------------------
# 一键切图入口：3x3 九宫格 / 1x4 走路精灵条 -> assets/*.gif
# ---------------------------------------------------------------------------

def _find_split_lines(img, count, axis, search_ratio=0.18):
    """在均匀网格线附近寻找前景像素最少的“谷底”分割线，避免 AI 精灵表间距略偏时切到手或头发。"""
    if count <= 1:
        return [0, img.width if axis == "x" else img.height]
    cut = remove_chroma_bg(img, defringe=False)
    w, h = cut.width, cut.height
    data = cut.data
    total = w if axis == "x" else h
    step = total / count
    radius = max(2, int(round(step * search_ratio)))

    # 计算每一列或每一行的不透明像素数
    if axis == "x":
        proj = [0] * w
        for y in range(h):
            row_off = y * w * 4
            for x in range(w):
                if data[row_off + x * 4 + 3] > 0:
                    proj[x] += 1
    else:
        proj = [0] * h
        for y in range(h):
            row_off = y * w * 4
            c = 0
            for x in range(w):
                if data[row_off + x * 4 + 3] > 0:
                    c += 1
            proj[y] = c

    lines = [0]
    for k in range(1, count):
        nom = int(round(k * step))
        lo = max(lines[-1] + 1, nom - radius)
        hi = min(total - 1, nom + radius)
        # 在搜索窗口内找前景最少的坐标，平局时选离均匀线最近的
        best = min(range(lo, hi + 1), key=lambda p: (proj[p], abs(p - nom)))
        lines.append(best)
    lines.append(total)
    return lines


def slice_grid(img, cols, rows, trim_bottom_ratio=0.0):
    """按智能谷底网格切分精灵表，并逐格抠底、去噪点。"""
    xs = _find_split_lines(img, cols, axis="x")
    ys = _find_split_lines(img, rows, axis="y")
    cells = []
    for r in range(rows):
        for c in range(cols):
            x0, x1 = xs[c], xs[c + 1]
            y0, y1 = ys[r], ys[r + 1]
            if trim_bottom_ratio > 0:
                y1 = y0 + max(1, int(round((y1 - y0) * (1.0 - trim_bottom_ratio))))
            cell = img.crop(x0, y0, x1, y1)
            cut = trim_and_clean(remove_chroma_bg(cell))
            cells.append(cut)
    return cells


def slice_sheet_to_assets(image_path, out_dir, layout="auto", pixel_grid=80, out_size=240):
    """将 AI 生成的精灵表自动切图并导出到 out_dir（默认为 assets/）。

    layout:
        - "3x3":  按 01_dizzy ~ 09_walk_left 顺序生成全部 9 个带微动的透明 GIF
        - "walk": 1x4 横向向右走路条 -> 生成 08_walk_right.gif 和镜像 09_walk_left.gif
        - "auto": 宽高比 >= 2.0 视为 1x4 走路条，否则视为 3x3 九宫格
    返回生成的文件名列表。
    """
    img = load_rgba(image_path)
    if layout == "auto":
        layout = "walk" if (img.width / max(1, img.height)) >= 2.0 else "3x3"

    os.makedirs(out_dir, exist_ok=True)
    written = []

    if layout == "walk":
        cells = slice_grid(img, cols=4, rows=1)
        right_frames = [
            normalize_sprite(c, pixel_grid=pixel_grid, out_size=out_size)
            for c in cells
        ]
        left_frames = [fr.flip_horizontal() for fr in right_frames]
        save_animated_gif(right_frames, 140, os.path.join(out_dir, "08_walk_right.gif"))
        save_animated_gif(left_frames, 140, os.path.join(out_dir, "09_walk_left.gif"))
        written.extend(["08_walk_right.gif", "09_walk_left.gif"])
        return written

    if layout == "3x3":
        cells = slice_grid(img, cols=3, rows=3)
        for name, cell in zip(DEFAULT_GIF_NAMES, cells):
            offsets, dur = _ANIM_PATTERNS.get(name, ([(0, 0)], 250))
            frames = [
                normalize_sprite(cell, pixel_grid=pixel_grid, out_size=out_size, offset_grid=off)
                for off in offsets
            ]
            save_animated_gif(frames, dur, os.path.join(out_dir, name))
            written.append(name)
        return written

    raise ValueError(f"不支持的布局：{layout}（可选 auto / 3x3 / walk）")
