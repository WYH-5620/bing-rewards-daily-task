"""Generate clean documentation diagrams (no external assets, pure Pillow)."""

from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "images"
S = 2  # supersampling for anti-aliased shapes and text

FONT_REG = r"C:\Windows\Fonts\msyh.ttc"
FONT_BOLD = r"C:\Windows\Fonts\msyhbd.ttc"


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONT_BOLD if bold else FONT_REG, size * S)


class Canvas:
    def __init__(self, width: int, height: int, bg: str) -> None:
        self.w = width
        self.h = height
        self.img = Image.new("RGB", (width * S, height * S), bg)
        self.draw = ImageDraw.Draw(self.img)

    def rr(self, box: tuple[int, int, int, int], radius: int, fill: str, outline: str | None = None, width: int = 1) -> None:
        b = tuple(v * S for v in box)
        self.draw.rounded_rectangle(b, radius=radius * S, fill=fill, outline=outline, width=width * S if outline else 1)

    def circle(self, cx: int, cy: int, r: int, fill: str) -> None:
        self.draw.ellipse(((cx - r) * S, (cy - r) * S, (cx + r) * S, (cy + r) * S), fill=fill)

    def text(self, xy: tuple[int, int], text: str, size: int, color: str, bold: bool = False, anchor: str = "la") -> None:
        self.draw.text((xy[0] * S, xy[1] * S), text, font=font(size, bold), fill=color, anchor=anchor)

    def wrap(self, xy: tuple[int, int], text: str, max_width: int, size: int, color: str, line_gap: int = 32, bold: bool = False) -> int:
        f = font(size, bold)
        lines: list[str] = []
        cur = ""
        for ch in text:
            trial = cur + ch
            if cur and self.draw.textlength(trial, font=f) > max_width * S:
                lines.append(cur)
                cur = ch
            else:
                cur = trial
        if cur:
            lines.append(cur)
        y = xy[1]
        for line in lines:
            self.draw.text((xy[0] * S, y * S), line, font=f, fill=color)
            y += line_gap
        return y

    def arrow_h(self, x1: int, x2: int, cy: int, color: str = "#7357D9") -> None:
        pts = [
            (x1 * S, (cy - 4) * S),
            ((x2 - 10) * S, (cy - 4) * S),
            ((x2 - 10) * S, (cy - 10) * S),
            (x2 * S, cy * S),
            ((x2 - 10) * S, (cy + 10) * S),
            ((x2 - 10) * S, (cy + 4) * S),
            (x1 * S, (cy + 4) * S),
        ]
        self.draw.polygon(pts, fill=color)

    def save(self, name: str) -> None:
        OUT.mkdir(parents=True, exist_ok=True)
        final = self.img.resize((self.w, self.h), Image.Resampling.LANCZOS)
        path = OUT / name
        final.save(path, optimize=True)
        print("DIAGRAM", path.name, final.size)


def make_workflow() -> None:
    c = Canvas(1320, 1120, "#F4F1FB")
    c.text((48, 32), "登录 · 检测 · 签到 三段式状态门控", 40, "#262233", bold=True)
    c.text((48, 90), "严格前置校验 · 状态本地持久化 · 签到过程不弹登录窗口", 22, "#6E687C")

    cards = [
        (48, "1", "登录账号", ["同窗口打开 Rewards 登录入口", "未登录自动跳转微软登录页", "成功后显示绿色「已登录」"], "#7357D9"),
        (476, "2", "检测连通性", ["只读读取登录状态与积分", "不执行签到、不弹登录窗口", "通过后解锁「一键签到」"], "#2E8B62"),
        (904, "3", "一键签到", ["五阶段后台隐藏执行", "点签到后不再弹出登录窗", "仅签到按钮显示「进行中」"], "#5E42C2"),
    ]
    for x, num, title, lines, accent in cards:
        c.rr((x, 145, x + 368, 375), 22, "#FFFFFF", "#E3DCF2", 1)
        c.rr((x, 145, x + 368, 153), 4, accent)
        c.circle(x + 46, 200, 23, accent)
        c.text((x + 46, 200), num, 22, "#FFFFFF", bold=True, anchor="mm")
        c.text((x + 82, 183), title, 28, "#262233", bold=True)
        for idx, line in enumerate(lines):
            c.text((x + 28, 244 + idx * 38), line, 20, "#514B5E")
    c.arrow_h(428, 466, 260)
    c.arrow_h(856, 894, 260)

    # Gate matrix
    c.rr((48, 410, 1272, 702), 22, "#FFFFFF", "#E3DCF2", 1)
    c.text((76, 432), "按钮可用性矩阵（状态保存到本机，重新打开仍保持）", 25, "#262233", bold=True)
    cols = [
        (76, "未登录", [
            ("#25865A", "登录账号：可点击"),
            ("#938CA0", "检测连通性：禁用"),
            ("#938CA0", "一键签到：禁用"),
        ]),
        (472, "已登录 · 未检测", [
            ("#25865A", "登录账号：显示已登录"),
            ("#25865A", "检测连通性：可点击"),
            ("#A3670B", "一键签到：禁用（提示先检测）"),
        ]),
        (868, "检测已通过", [
            ("#25865A", "登录账号：显示已登录"),
            ("#25865A", "检测连通性：可重新检测"),
            ("#25865A", "一键签到：已解锁可点击"),
        ]),
    ]
    for x, label, rows in cols:
        c.rr((x, 486, x + 376, 682), 16, "#F8F7FC")
        c.text((x + 20, 500), label, 23, "#3C354B", bold=True)
        for idx, (dot_color, text) in enumerate(rows):
            cy = 556 + idx * 42
            c.circle(x + 28, cy, 6, dot_color)
            c.text((x + 44, cy - 14), text, 20, "#3C354B")

    # Pipeline
    c.rr((48, 735, 1272, 1072), 22, "#FFFFFF", "#E3DCF2", 1)
    c.text((76, 756), "五阶段执行流水线（固定顺序 · 后台隐藏执行）", 25, "#262233", bold=True)
    stages = [
        ("每日活动", "固定 3 项", "点击后回读"),
        ("日常任务", "动态数量", "跳过锁定项"),
        ("APP 签到", "类型 103", "日期幂等"),
        ("APP 阅读", "类型 101", "先查后补"),
        ("必应搜索", "按积分缺口", "逐次核对"),
    ]
    for i, (t, sub, foot) in enumerate(stages):
        x = 76 + i * 241
        c.rr((x, 812, x + 204, 946), 16, "#F2EDFF", "#D8CCFF", 1)
        c.text((x + 102, 836), t, 23, "#4B2FB0", bold=True, anchor="ma")
        c.text((x + 102, 878), sub, 20, "#332D3D", anchor="ma")
        c.text((x + 102, 912), foot, 18, "#7A7288", anchor="ma")
        if i < 4:
            c.arrow_h(x + 209, x + 236, 879, "#A48BF2")
    c.wrap(
        (76, 974),
        "异常保护：阶段失败显示「—」且不计入完成百分比；登录中途失效立即中止本轮，提示重新登录并检测连通性。",
        1168,
        20,
        "#6E687C",
        line_gap=30,
    )
    c.save("workflow-gates.png")


def make_search_reconcile() -> None:
    c = Canvas(1320, 850, "#F4F1FB")
    c.text((48, 32), "搜索积分核对：按真实积分缺口补跑", 38, "#262233", bold=True)
    c.text((48, 86), "区分「打开网页次数」与「微软实际计分次数」，不再盲目把次数改大", 22, "#6E687C")

    # Comparison cards
    c.rr((48, 140, 640, 356), 22, "#FFF2F3", "#F3C6CC", 1)
    c.text((76, 162), "旧逻辑：只数页面打开次数", 26, "#B83A4B", bold=True)
    for i, line in enumerate(["打开 20 次搜索页就记为 20/20", "微软只认可 19 次 → 到账 57/60 分", "本地却显示完成，差的 3 分被漏掉"]):
        c.text((76, 216 + i * 38), line, 21, "#5A2A31")

    c.rr((680, 140, 1272, 356), 22, "#EDF8F2", "#BFE6D0", 1)
    c.text((708, 162), "现在：读取服务端积分进度", 26, "#1D754D", bold=True)
    for i, line in enumerate(["接口返回 progress=57, max=60", "每次 3 分 → 换算为有效 19/20 次", "识别真实缺口：只差 1 次（3 积分）"]):
        c.text((708, 216 + i * 38), line, 21, "#1F4D37")

    # Four steps
    steps = [
        ("① 读取积分面板", ["progress = 57", "max = 60", "单次 3 积分"]),
        ("② 换算有效次数", ["57 ÷ 3 = 19 次", "目标共 20 次", "真实还差 1 次"]),
        ("③ 按缺口补跑", ["默认间隔 8–15 秒", "积分增加才确认", "未计入自动复核"]),
        ("④ 服务端再确认", ["到账才更新计数", "60/60 标记完成", "再次核对不清零"]),
    ]
    for i, (title, lines) in enumerate(steps):
        x = 48 + i * 316
        c.rr((x, 398, x + 276, 638), 20, "#FFFFFF", "#E3DCF2", 1)
        c.rr((x, 398, x + 276, 406), 4, "#7357D9")
        c.text((x + 22, 424), title, 24, "#3D288F", bold=True)
        for j, line in enumerate(lines):
            c.text((x + 22, 480 + j * 42), line, 21, "#3C354B")
        if i < 3:
            c.arrow_h(x + 281, x + 311, 518, "#8A6DE5")

    c.rr((48, 674, 1272, 810), 20, "#FFFFFF", "#E3DCF2", 1)
    c.wrap(
        (76, 696),
        "兜底与安全边界：仅当服务端积分进度接口不可用时，才退回本地记录与「每日搜索次数（兜底）」。每轮设有补跑安全上限；连续未计入会等待复核，达到上限仍缺分时如实显示「微软仍差 N 积分」。",
        1168,
        20,
        "#514B5E",
        line_gap=32,
    )
    c.save("search-reconcile.png")


if __name__ == "__main__":
    make_workflow()
    make_search_reconcile()