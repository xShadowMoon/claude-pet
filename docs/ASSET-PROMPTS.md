# AI 像素风桌宠素材通用提示词手册（Codex Mini 像素风）

想把自己的原创角色、喜欢的 OC 或宠物做成 **Claude Pet** 桌宠？不需要自己逐帧画像素画，直接复制下面的通用提示词喂给 **Gemini / GPT Image / 即梦 / Midjourney** 等支持生图或参考图的 AI，再通过桌宠自带的 **「从 AI 精灵表导入」** 功能，几秒钟就能自动抠底切图并生成全套 9 个透明像素动图！

> **画风统一标准**：16-bit 复古 Q 版 2 头身像素精灵（类似 Codex mini 桌宠），清晰 1px 深色像素描边、有限干净色板、无抗锯齿、纯 `#00FF00` 绿幕背景。

---

## 快速流程（3 步换皮）

1. **生成 3×3 九宫格精灵表**（用下方【模板一】，把 `[这里填你的角色描述]` 替换成你的角色特征，也可以直接附上你的角色立绘/头像当参考图）。
2. *(可选，走路更丝滑)* **生成 1×4 侧面走路条**（把模板一生成的图作为参考图，用下方【模板二】生成 4 帧侧身走路动画）。
3. **一键导入桌宠**：
   - **图形界面**：右键桌宠 → **外观与位置 → 角色素材 → 从 AI 精灵表导入…**，选中刚生成的图片（先导 3×3 九宫格，再导 1×4 走路条覆盖左右走），自动抠除绿幕、切帧并即时热重载换皮！
   - **命令行**：双击或运行 `pet.bat slice 你的精灵表.png`（程序会根据宽高比自动识别 3×3 九宫格或 1×4 走路条，也可加 `--layout 3x3` 或 `--layout walk`）。

> 提示：你甚至只放 **1 张** 自己喜欢的 GIF 进 `assets/` 文件夹也能直接跑，缺失的动作会自动回退到已有待机图；随时可在右键菜单 **恢复默认角色**。

---

## 模板一：3×3 九宫格全套动作提示词（一步出 9 格）

复制下方英文提示词（生图模型对英文像素约束遵循度最高），只需修改 `CHARACTER DESCRIPTION` 段落，或者直接上传你的角色参考图并写 `the exact character from the reference image`：

```text
True low-resolution 16-bit retro PIXEL ART sprite sheet (authentic chunky visible square pixels, crisp 1-pixel dark outline, zero smooth vector lines, zero anti-aliasing, limited clean color palette, Codex mini / Game Boy Advance chibi desktop pet style), arranged in a clean evenly spaced 3x3 grid on a completely flat, solid pure neon green background (#00FF00) with NO grid lines, NO borders, NO text, NO labels, NO floor shadows.

CHARACTER DESCRIPTION:
[在这里填写你的角色描述，例如：A cute 2-head-tall chibi silver-haired anime girl wearing a white and sky-blue sailor uniform with a pink chest bow, a yellow X-shaped hairpin, sleepy sky-blue eyes, white socks, and tiny brown shoes / 或直接写：The exact character from the reference image in 2-head-tall chibi pixel art proportions]

CRITICAL LAYOUT RULES:
- Every single cell must show the FULL BODY from top of head down to both feet/shoes, with generous empty pure #00FF00 green margin around every sprite.
- Identical character height, proportions, outfit, and pixel density across all 9 sprites.
- Strictly NO text, NO numbers, NO captions, NO dividing lines anywhere.

Exact 3x3 grid order (left-to-right, top-to-bottom):
Row 1, Col 1 (01_dizzy): DIZZY / ERROR - spiral dizzy pixel eyes, tiny yellow stars spinning above head, hands up flustered.
Row 1, Col 2 (02_smug): SMUG / DONE - confident playful smirk, proud squinting eyes, hands on hips, tiny sparkle beside head.
Row 1, Col 3 (03_happy): HAPPY / WORKING - joyful curved smiling eyes, cheerful arms raised waving or celebrating with energy.
Row 2, Col 1 (04_smile): SMILE / REST - peaceful closed-eye gentle smile, sitting cozy and relaxed, tiny Zz icon nearby.
Row 2, Col 2 (05_surprised): SURPRISED / ALERT - wide surprised pixel eyes, hopping slightly, bright exclamation mark ! beside head.
Row 2, Col 3 (06_idle): IDLE - calm front-facing standing pose with default neutral/cute expression, hands at sides.
Row 3, Col 1 (07_shy): THINKING / SHY - thoughtful cute pose with one hand near chin, slight blush, looking slightly aside.
Row 3, Col 2 (08_walk_right): WALKING RIGHT - 3/4 side view facing RIGHT mid-stride walking forward.
Row 3, Col 3 (09_walk_left): WALKING LEFT - 3/4 side view facing LEFT mid-stride walking forward.

Pure flat solid #00FF00 neon green background only.
```

---

## 模板二（可选进阶）：1×4 丝滑侧身走路精灵条

想要走路动画有真正的 4 帧迈步循环（而不是单帧蹦跳），把【模板一】生成的图作为参考图，选 **16:9 宽图比例** 生成这张 1×4 走路条，再用「从 AI 精灵表导入」导入一次，会自动覆盖 `08_walk_right.gif` 并自动镜像生成 `09_walk_left.gif`：

```text
True low-resolution 16-bit retro PIXEL ART 4-frame side-view walk cycle sprite sheet of the exact same chibi character from the reference image, matching the exact same chunky pixel size, dark 1-pixel outline, palette, and proportions, arranged in a single clean horizontal 1x4 row walking toward the RIGHT on a completely flat, solid pure neon green background (#00FF00).

CRITICAL RULES:
- Full body from head to shoes with generous pure #00FF00 green margin on all sides.
- Identical character height and scale in all 4 frames.
- Strictly NO text, NO labels, NO grid lines, NO ground shadows.

Exact 1x4 horizontal sequence (all 4 frames facing RIGHT):
Frame 1 (leftmost): Right foot forward stride, arms swinging opposite.
Frame 2 (second): Passing mid-stride, body bouncing slightly higher, feet close together.
Frame 3 (third): Left foot forward stride, arms swinging opposite.
Frame 4 (rightmost): Passing mid-stride returning to neutral with cute chibi bounce.

Pure flat solid #00FF00 neon green background only.
```

---

## 常见出图调优小贴士

- **如果角色本身有亮绿色衣服/头发**：把提示词里的 `pure neon green background (#00FF00)` 改成 `pure bright magenta background (#FF00FF)`，切图器会自动采样四角底色，一样可以一键抠干净！
- **如果 AI 画成了平滑矢量风而不是像素画**：在提示词开头加上 `chunky 48x48 pixel art sprite, visible square pixels, Game Boy Advance pixel art, NO smooth vector curves`，或者把本项目 `assets/default/06_idle.gif` 一并作为“画风参考图”传给 AI。
- **如何开启清晰像素颗粒显示**：右键桌宠 → **外观与位置 → 像素锐利模式**（默认已开启，使用邻近插值渲染，任意缩放都不发糊）。
