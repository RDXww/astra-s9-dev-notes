# -*- coding: utf-8 -*-
"""AstraS9 板卡俯视图接口标注（v5）

- 单点接口：注释框 + 水平引线（必要时 2 段折线）落到元件边缘
- 成列接口（J9-J1 / FAN1-6）：括号（spine + 刻度）+ 一条水平引线到注释框
- 主芯片：功能直接写在封装上，不引线

可复现性说明
------------
本脚本只负责“在照片上画标注”，底图 ``board-photo.jpg`` 是作者自备的
同角度实物俯视照片，**未随仓库分发**（见 .gitignore），因此标注 PNG
不能由脚本独立重渲染。需要重渲染时：

1. 自备一张与仓库内 ``docs/03-pinout-annotated.png`` 同角度、同裁切的
   板卡俯视照片，命名为 ``board-photo.jpg``，放到本脚本同目录
   （``scripts/tools/``）下；或用第一个命令行参数 / 环境变量
   ``BOARD_PHOTO`` 指定照片路径；
2. 输出路径默认是仓库内 ``docs/03-pinout-annotated.png``，可用第二个
   参数 / 环境变量 ``BOARD_OUT`` 覆盖；
3. 脚本会按候选列表探测本机中文字体（微软雅黑 / 黑体 / 苹方 /
   Noto CJK / 文泉驿），全部缺失时给出明确报错。

注意：不得使用上游 Astra_S9_FPGA 仓库 Examples 内的版权照片作为底图。
"""
import os
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]

DEFAULT_SRC = HERE / "board-photo.jpg"
DEFAULT_OUT = REPO_ROOT / "docs" / "03-pinout-annotated.png"

SRC = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(os.environ.get("BOARD_PHOTO", str(DEFAULT_SRC)))
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(os.environ.get("BOARD_OUT", str(DEFAULT_OUT)))

PAD_L, PAD_T, PAD_R, PAD_B = 470, 130, 400, 180
BLK = 74

# 中文字体候选：Windows 微软雅黑/黑体，macOS 苹方，Linux Noto/文泉驿
FONT_BOLD_CANDIDATES = [
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
]
FONT_REG_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
]


def load_font(candidates, size):
    for path in candidates:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    raise SystemExit(
        "错误：未找到可用的中文字体（已探测：\n  "
        + "\n  ".join(candidates)
        + "\n请安装微软雅黑/黑体、Noto Sans CJK 或文泉驿字体后重试；"
        "也可修改本脚本顶部字体候选列表。"
    )


if not SRC.is_file():
    raise SystemExit(
        "错误：找不到底图照片：%s\n"
        "标注图不可由本脚本独立重渲染：底图为作者自备的同角度实物照片，"
        "未随仓库分发。\n"
        "请自备同角度板卡俯视照片命名为 board-photo.jpg 放到 "
        "scripts/tools/ 下，或用 `python annotate_figure.py <照片路径> "
        "[输出PNG路径]` 指定（也可用 BOARD_PHOTO / BOARD_OUT 环境变量）。"
        % SRC
    )

img = Image.open(SRC).convert("RGB")
W, H = img.size
CW, CH = W + PAD_L + PAD_R, H + PAD_T + PAD_B
canvas = Image.new("RGB", (CW, CH), (250, 250, 248))
canvas.paste(img, (PAD_L, PAD_T))
d = ImageDraw.Draw(canvas)

fT = load_font(FONT_BOLD_CANDIDATES, 24)
fS = load_font(FONT_REG_CANDIDATES, 17)
fC = load_font(FONT_BOLD_CANDIDATES, 20)
fC2 = load_font(FONT_BOLD_CANDIDATES, 18)
fC3 = load_font(FONT_BOLD_CANDIDATES, 16)

GREEN = (26, 35, 126)   # 靛蓝：在绿色 PCB 上对比最强
CYAN = (0, 121, 137)


def PX(x):
    return x + PAD_L


def PY(y):
    return y + PAD_T


def leader(pts, color, w=4):
    p = [(PX(x), PY(y)) for x, y in pts]
    d.line(p, fill=(255, 255, 255), width=w + 5, joint="curve")
    d.line(p, fill=color, width=w, joint="curve")


def tick(x1, x2, y, color, w=3):
    d.line([(PX(x1), PY(y)), (PX(x2), PY(y))], fill=(255, 255, 255), width=w + 4)
    d.line([(PX(x1), PY(y)), (PX(x2), PY(y))], fill=color, width=w)


def dot(x, y, color, r=10):
    d.ellipse([PX(x) - r - 3, PY(y) - r - 3, PX(x) + r + 3, PY(y) + r + 3], fill=(255, 255, 255))
    d.ellipse([PX(x) - r, PY(y) - r, PX(x) + r, PY(y) + r], fill=color)
    d.ellipse([PX(x) - r + 4, PY(y) - r + 4, PX(x) + r - 4, PY(y) + r - 4], fill=(255, 255, 255))


def bracket(xspine, y0, y1, ticks, xend, color):
    d.line([(PX(xspine), PY(y0)), (PX(xspine), PY(y1))], fill=(255, 255, 255), width=7)
    d.line([(PX(xspine), PY(y0)), (PX(xspine), PY(y1))], fill=color, width=3)
    for ty in ticks:
        tick(xspine, xend, ty, color)


def lbox(oy, t1, t2, color, pts=None, dot_at=None):
    x0, x1 = 18, PAD_L - 22
    y0, y1 = PY(oy), PY(oy) + BLK
    if pts:
        leader(pts, color)
    if dot_at:
        dot(dot_at[0], dot_at[1], color)
    d.rounded_rectangle([x0, y0, x1, y1], 9, fill=(255, 255, 255), outline=color, width=3)
    d.rectangle([x0 + 1, y0 + 7, x0 + 9, y1 - 7], fill=color)
    d.text((x0 + 20, y0 + 7), t1, font=fT, fill=color)
    d.text((x0 + 20, y0 + 43), t2, font=fS, fill=(78, 78, 78))


def rbox(oy, t1, t2, color, pts=None, dot_at=None):
    x0, x1 = PX(W + 24), CW - 18
    y0, y1 = PY(oy), PY(oy) + BLK
    if pts:
        leader(pts, color)
    if dot_at:
        dot(dot_at[0], dot_at[1], color)
    d.rounded_rectangle([x0, y0, x1, y1], 9, fill=(255, 255, 255), outline=color, width=3)
    d.rectangle([x1 - 9, y0 + 7, x1 - 1, y1 - 7], fill=color)
    d.text((x0 + 18, y0 + 7), t1, font=fT, fill=color)
    d.text((x0 + 18, y0 + 43), t2, font=fS, fill=(78, 78, 78))


def chip_text(x, y, text, font, color=(255, 255, 255)):
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, 1), (-1, 1), (1, -1)):
        d.text((PX(x) + dx, PY(y) + dy), text, font=font, fill=(25, 35, 40))
    d.text((PX(x), PY(y)), text, font=font, fill=color)


# ============ 左侧 ============
lbox(94, "BZ1 蜂鸣器", "MIO39 · 上电提示音", (224, 138, 0),
     [(-22, 131), (600, 131), (600, 176)], (600, 176))

lbox(176, "JP1–JP4 启动模式跳线", "TF 卡 = 0/1/0/1 · JTAG = 0/0/0/0", (217, 43, 43),
     [(-22, 213), (308, 213)], (308, 213))

lbox(330, "J11 microSD 卡槽", "SD0 四线 · 系统盘 rootfs", (21, 101, 192),
     [(-22, 367), (118, 367)], (118, 367))

lbox(412, "J12 UART1 调试串口", "1=RXD 2=GND 3=TXD · ttyPS0", (106, 27, 154),
     [(-22, 442), (405, 442)], (405, 442))

lbox(500, "S2 用户按键", "MIO51 · 原 ip reset 键", (173, 20, 87),
     [(-22, 537), (212, 537)], (212, 537))

lbox(640, "J13 千兆以太网口", "Enet0 / RGMII · 经 T1 变压器", (0, 121, 107),
     [(-22, 677), (192, 677)], (192, 677))

lbox(880, "S1 用户按键", "MIO47 · 与 PS_SRST 之间为 NC", (173, 20, 87),
     [(-22, 917), (137, 917)], (137, 917))

# J10 为 2×7（14 针）2.54mm 座；端点落在上排第 4 针孔中心（照片坐标约 413,1071）
lbox(1003, "J10 JTAG 调试口", "图纸与实物均为 2×7（14 针）", (78, 52, 46),
     [(-22, 1040), (413, 1040), (413, 1071)], (413, 1071))

# ============ 右侧 ============
# J9–J1：括号 + 水平引线（从括号下端引出，避开风扇列）
bracket(1368, 152, 1042,
        [176, 258, 362, 505, 605, 712, 825, 905, 1020], 1352, GREEN)
rbox(1005, "J9 → J1 九组算力板接口", "2×9 18 针 · I2C 两组共享", GREEN,
     [(W + 24, 1042), (1368, 1042)])

# FAN1–6：括号 + 水平引线
bracket(1636, 130, 930, [157, 318, 465, 620, 760, 895], 1622, CYAN)
rbox(860, "FAN1–FAN6 风扇座", "4pin · PWM 共用 / 测速 6 路", CYAN,
     [(W + 24, 897), (1636, 897)])

# J14/J15 12V 电源输入
rbox(1173, "J14 12V 电源输入（3×2）", "D15=电源灯(绿) · D16=TVS", (183, 28, 28),
     [(W + 24, 1210), (1410, 1210)], (1410, 1210))

# ============ 主芯片功能写在封装上 ============
chip_text(818, 452, "U1 Zynq-7010", fC)
chip_text(792, 496, "PS + PL 主控", fC3)
chip_text(520, 352, "U5 NAND 256MB", fC2)
chip_text(748, 700, "U3 / U4 DDR3", fC2, (235, 235, 235))
# U8 PHY 位置在 T1 白色丝印标签上，字压字不可读，改为在文档中说明

# ============ 底部注记 ============
fr = load_font(FONT_REG_CANDIDATES, 19)
lines = [
    "底图：实物俯视，丝印 AntMiner_ControlBoard_XC7Z010_V1.3（作者自备照片，未随仓库分发）",
    "引脚定义以原理图 p4（MIO 球号）为主、AstraS9.xdc 交叉核对；XDC 仅约束 43 个 MIO，"
    "MIO28–33/39/46/50/52/53 球号来自原理图 p4（见 docs/02 附录 A）",
    "J1–J9 均为 2×9（18 针）：针 8/7/6 为 A0/A1/A2 地址 strap（4.7K），针 17 为 NC；"
    "I2C 为两组共享总线（J1–J5 组1、J6–J9 组2），附录 B 为九链网络映射",
    "J14 为 3×2 的 12V 电源座（J15/J16 为 4pin）；电源灯 D15（绿色 LED + R158 220Ω，V3P3 供电），"
    "D16=SMBJ15(C)A 双向 TVS（只钳位、不发光）；J12=UART1=serial0=ttyPS0；详见 docs/02 §14 附录 C",
]
for i, ln in enumerate(lines):
    d.text((PX(0), PY(H + 24) + i * 28), ln, font=fr, fill=(110, 110, 110))

d.rectangle([PAD_L - 2, PAD_T - 2, PAD_L + W + 1, PAD_T + H + 1], outline=(200, 200, 196), width=2)

OUT.parent.mkdir(parents=True, exist_ok=True)
canvas.save(OUT)
print("saved", OUT, canvas.size)
