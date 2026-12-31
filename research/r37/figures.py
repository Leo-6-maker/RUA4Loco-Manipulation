"""Small self-contained figures from released R37 tables. Standard library only."""

import argparse
import html
from pathlib import Path

from research.r37.records import REPORT, check, create, rows

NAVY = "#152e42"
QUIET = "#476478"
TEAL = "#046853"
RUST = "#a53b20"
AMBER = "#885915"
ACCENT = "#355caa"
ARMS = ("C0", "C1", "C2", "C3")
METHOD = ("原策略", "五次上限", "单步停滞", "参考余量")
EXPLANATION = {
    "no_intervention": "未介入",
    "outside_overlap": "超出共窗",
    "unmeasured": "缺配对",
    "earlier_physical_difference": "物理先分叉",
    "unmatched_local_inputs": "输入未配齐",
    "same_choice": "同输入同选",
    "matched_local_difference": "同输入异选",
}


class Canvas:
    def __init__(self, title, desc, w, h):
        self.w, self.h = w, h
        self.content = [
            f'<svg xmlns="http://www.w3.org/2000/svg" role="img" width="{w}" height="{h}" viewBox="0 0 {w} {h}" aria-labelledby="title desc">',
            f'<title id="title">{html.escape(title)}</title>',
            f'<desc id="desc">{html.escape(desc)}</desc>',
            '<style>text{font-family:"Microsoft YaHei","Noto Sans CJK SC","PingFang SC",sans-serif;font-variant-numeric:tabular-nums}</style>',
        ]
        self.rect(0, 0, w, h, "#ffffff")

    def rect(self, x, y, w, h, color, r=0):
        self.content.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{color}"/>'
        )

    def line(self, x1, y1, x2, y2, color="#cddce4", width=1):
        self.content.append(
            f'<path d="M{x1},{y1}L{x2},{y2}" stroke="{color}" stroke-width="{width}" fill="none"/>'
        )

    def text(self, x, y, label, size=15, color=NAVY, weight=400, align="start"):
        self.content.append(
            f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" font-weight="{weight}" text-anchor="{align}">{html.escape(str(label))}</text>'
        )

    def hint(self, label):
        self.content.append("<g><title>" + html.escape(label) + "</title>")

    def finish(self):
        return ("\n".join(self.content + ["</svg>"]) + "\n").encode()


def board(root, stage):
    ledger = rows(root / stage / "ledger.csv")
    plain = rows(root / "diagnostics" / stage / "exposure.csv")
    blocks = list(dict.fromkeys(r["block_id"] for r in ledger))
    table = {(r["block_id"], r["arm"]): r for r in ledger}
    comp = {(r["block_id"], r["comparison"]): r for r in plain}
    n = len(blocks)
    check(
        len(table) == len(ledger) == 4 * n and len(comp) == len(plain) == 3 * n, "incomplete plot"
    )
    phase = {"D": "开发", "V": "新输入留出"}[stage]
    title = f"{stage} 批 · 42 秒安全物理交付"
    desc = "每行是一次四臂配对。左侧为原始判定，右侧给出已证分差和第一次放置额外干预时的可比性。"
    y0 = 204
    h = y0 + 37 * n + 141
    pic = Canvas(title, desc, 1216, h)
    pic.rect(0, 0, 1216, 6, TEAL)
    pic.text(36, 39, f"RUA   /   R37     ·     {phase}     /     {n} 区组  ×  4 臂", 16, TEAL, 700)
    pic.text(36, 83, title, 31, NAVY, 700)
    pic.text(1180, 38, "Go2-X5    ·    G1    /    H1    /    XR    /    R1", 15, QUIET, 500, "end")
    pic.text(
        1180,
        82,
        f"已启动 {sum(r['started'] == '1' for r in ledger)} / {len(ledger)} 格",
        17,
        NAVY,
        600,
        "end",
    )
    pic.line(36, 104, 1180, 104)
    pic.text(36, 139, "输入条件", 17, NAVY, 700)
    pic.text(36, 180, "区组", 14, QUIET)
    pic.text(110, 180, "模板", 14, QUIET)
    pic.text(172, 180, "时延", 14, QUIET)
    pic.text(662, 138, "C3 减对照的已证分差及初次介入条件", 17, NAVY, 700)
    for j, arm in enumerate(ARMS):
        x = 275 + 105 * j
        color = TEAL if arm == "C3" else NAVY
        pic.text(x, 138, f"{arm}  {METHOD[j]}", 15, color, 700, "middle")
        count = sum(table[b, arm]["at42"] == "1" for b in blocks)
        pic.text(x, 181, f"{count}/{n}", 25, color, 700, "middle")
        if j < 3:
            pic.text(744 + 171 * j, 180, "C3 − " + arm, 16, QUIET, 600, "middle")
    pic.line(36, 195, 1180, 195)
    for i, block in enumerate(blocks):
        yy = y0 + i * 37
        if not i % 2:
            pic.rect(29, yy, 1158, 36, "#f5f8fa")
        b = table[block, "C0"]
        pic.text(36, yy + 24, block, 16, NAVY, 700)
        pic.text(111, yy + 24, b["template"], 15)
        pic.text(172, yy + 24, b["delay_ms"] + " ms", 14, QUIET)
        for j, arm in enumerate(ARMS):
            x = 275 + 105 * j
            z = table[block, arm]
            tone, text, bg = (
                {
                    "1": (TEAL, "交付", "#dcf2e9"),
                    "0": (RUST, "失败", "#fce7df"),
                    "NA": (AMBER, "未知", "#fff0d2"),
                }
            )[z["at42"]]
            if z["started"] == "0":
                tone, text, bg = QUIET, "未启", "#e9eff3"
            elif z["at42"] == "1" and z["delivered_exit42"] != "1":
                text = "交付*"
            pic.hint(
                f"{block} / {arm}   #{z['order']}  {text}   {z['category']}   {z.get('abort_reason', 'NA')}"
            )
            pic.rect(x - 46, yy + 3, 92, 30, bg, 4)
            pic.text(x, yy + 23, text, 15, tone, 600, "middle")
            if z["changed"] == "1":
                pic.rect(x + 31, yy + 14, 8, 8, ACCENT, 2)
            pic.content.append("</g>")
        for j, arm in enumerate(ARMS[:3]):
            p = comp[block, "C3-" + arm]
            x = 670 + 171 * j
            value = int(p["credited_delta"])
            check(
                value
                == int(table[block, "C3"]["at42"] == "1") - int(table[block, arm]["at42"] == "1"),
                "unbound credit",
            )
            pic.hint(
                f"C3 vs {arm} · {p['result']} · 首次额外干预 {p['intervention_ms']} ms · 物理首差 {p['first_state_ms']} ms"
            )
            pic.text(
                x,
                yy + 24,
                {1: "+1", -1: "−1", 0: "0"}[value],
                16,
                {1: TEAL, -1: RUST, 0: QUIET}[value],
                700,
            )
            color = ACCENT if p["exposure"] == "matched_local_difference" else QUIET
            pic.text(x + 38, yy + 24, EXPLANATION[p["exposure"]], 14, color)
            pic.content.append("</g>")
    y = y0 + 37 * n + 8
    pic.line(36, y, 1180, y)
    pic.rect(37, y + 23, 9, 9, ACCENT, 2)
    pic.text(
        57, y + 33, "发生额外等待或转放手。未介入表示两臂都没改变放置动作。时延为额外 XR 延迟。", 15
    )
    pic.text(
        36,
        y + 63,
        "仅交付记 1 分。未知与未启动保留在分母，分差不能直接当作救回。星号表示交付但缺少符合标准的物理撤离。",
        15,
    )
    pic.text(
        36,
        y + 93,
        "同输入只核对该拍观测、特征和近期命令。两臂按各自时钟冷启动，未证明全部隐状态一致。",
        15,
        QUIET,
    )
    return pic.finish()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("stage", choices=["D", "V"])
    cli.add_argument("output", type=Path)
    cli.add_argument("--reports", type=Path, default=REPORT)
    args = cli.parse_args()
    create(args.output, board(args.reports, args.stage))
