"""Render both language editions of the architecture and operating diagrams."""

from html import escape
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[1] / "docs" / "assets"


class Diagram:
    def __init__(self, lang, name, height, title, description):
        self.lang, self.name, self.height = lang, name, height
        self.parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="900" height="{height}" viewBox="0 0 900 {height}" role="img" aria-labelledby="title desc" lang="{lang}">',
            f'<title id="title">{escape(title)}</title><desc id="desc">{escape(description)}</desc>',
            '<defs><marker id="arrow" markerUnits="userSpaceOnUse" markerWidth="9" markerHeight="10" refX="8" refY="5" orient="auto"><path d="M1 1 8 5 1 9" fill="none" stroke="#37776e" stroke-width="1.8"/></marker></defs>',
            '<style>text{font-family:Inter,-apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif}</style>',
            f'<rect width="900" height="{height}" rx="18" fill="#f3f6f2"/>',
        ]
        self.text(30, 43, title, 27, "#142f2d", 700)

    def text(self, x, y, value, size=16, color="#304946", weight=450):
        self.parts.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" font-weight="{weight}">{escape(value)}</text>')

    def card(self, x, y, w, h, title, lines, accent=False):
        fill, ink, muted = ("#164c46", "#ffffff", "#d0eee5") if accent else ("#ffffff", "#163a35", "#415c58")
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="11" fill="{fill}" stroke="#bed3ca"/>')
        self.text(x + 16, y + 28, title, 18, ink, 680)
        for i, line in enumerate(lines):
            self.text(x + 16, y + 53 + 21 * i, line, 15, muted)

    def arrow(self, d):
        self.parts.append(f'<path d="{d}" fill="none" stroke="#37776e" stroke-width="2" stroke-linejoin="round" marker-end="url(#arrow)"/>')

    def save(self):
        folder = ASSETS / self.lang
        folder.mkdir(parents=True, exist_ok=True)
        (folder / (self.name + ".svg")).write_text("\n".join(self.parts + ["</svg>", ""]), encoding="utf-8")


def diagrams(lang):
    def t(en, zh):
        return en if lang == "en" else zh

    d = Diagram(lang, "architecture", 336, t("One queue for work that shares a machine", "共用一台开发机的项目，共用一本队列账本"),
                t("Plans enter a local ledger. A worker returns a candidate. The reviewer decides when the queue advances.",
                  "计划进入本机账本，执行者交回候选，由指定审阅者决定何时切换队首。"))
    d.card(30, 82, 202, 90, t("Planning GPT", "负责人和规划 GPT"),
           [t("Goals + boundaries", "目标与权限边界"), t("Name the reviewer", "指定独立审阅者")])
    d.card(30, 194, 202, 90, t("Reviewing GPT", "独立审阅者"),
           [t("Inspect frozen files", "检查冻结文件"), t("Return a decision", "回传签收或退回决定")])
    d.card(287, 107, 264, 132, "RunSlip", [t("CLI → SQLite event ledger", "CLI → SQLite 事件账本"),
           t("FIFO · claims · approvals", "队列顺序 · 资源占用 · 审批"), t("Frozen files + receipt IDs", "冻结文件与回执编号")], True)
    d.card(608, 65, 262, 65, t("Codex CLI  ·  live", "Codex CLI  ·  真实执行"),
           [t("v1 manifest → external run ID", "v1 清单 → 外部运行编号")])
    d.card(608, 145, 262, 65, t("Fixture worker  ·  offline", "虚构执行端  ·  离线"),
           [t("Managed route → local receipt", "受管路由 → 本机检查回执")])
    d.card(608, 225, 262, 65, t("Shared iOS simulator", "共享 iOS 模拟器"),
           [t("Host lock + observed return", "主机设备锁与实际归还观察")])
    d.arrow("M232 124H257V145H284")
    d.arrow("M287 201H249V218H235"); d.arrow("M232 253H267V222H284")
    d.arrow("M551 177H577V97H605"); d.arrow("M577 177H605"); d.arrow("M577 177V257H605")
    d.text(30, 318, t("The next project starts when the named reviewer accepts the frozen submission.",
                        "指定审阅者签收本次冻结候选，下一项目才可开工。"), 16, "#205e54")
    d.save()

    d = Diagram(lang, "flow", 305, t("From a plan to the next project", "从计划到下一项目"),
                t("The managed offline path binds the plan, approval, frozen bytes and returned decision.",
                  "受管离线路径将计划、审批、冻结字节和审阅决定绑定。"))
    cards = [(30, 65, t("Preview", "分工预览"), t("Inputs, scope, costs", "输入、范围、预算")),
             (330, 65, t("Approve the digest", "批准计划摘要"), t("Operator and expiry", "操作人及到期时间")),
             (630, 65, t("Inspect frozen files", "检查冻结文件"), t("Local fixture receipt", "保存本地夹具回执")),
             (630, 186, t("Return the resource", "归还资源"), t("Submit bound evidence", "提交绑定候选的证据")),
             (330, 186, t("Independent review", "独立验收"), t("Read the exact candidate", "审阅本次冻结候选")),
             (30, 186, t("Advance the queue", "切换队首"), t("Only after acceptance", "收到有效签收后放行"))]
    for x, y, title, sub in cards:
        d.card(x, y, 240, 80, title, [sub], x == 330 and y == 186)
    for line in ("M270 105H327", "M570 105H627", "M750 145V183", "M630 226H573", "M330 226H273"):
        d.arrow(line)
    d.text(30, 291, t("Managed offline route · the next project needs its own approval.", "受管离线路由 · 下一项目需要单独批准。"), 15)
    d.save()

    d = Diagram(lang, "recovery", 312, t("Recover the existing attempt", "从原执行记录恢复"),
                t("Unknown ownership holds the queue. Inspect the original receipt and resource before retrying.",
                  "归属不明时保留队首。重试前检查原回执与资源。"))
    d.card(30, 108, 194, 96, t("Interrupted", "执行中断"), [t("Lost connection", "连接中断"), t("or uncertain return", "或资源归还待核实")])
    d.card(265, 97, 249, 120, t("Hold the queue", "保留队首"), [t("Keep run ID and claims", "保留运行号与占用"),
           t("Check receipt, process", "核对原回执、进程"), t("and device state", "以及设备实际状态")], True)
    d.card(570, 58, 300, 65, t("Still unknown → wait", "仍待核实 → 等待"), [t("Keep original ownership", "保留原归属")])
    d.card(570, 141, 300, 65, t("Receipt found → resume", "找到回执 → 续接"), [t("Reconcile the original ID", "按原编号对账")])
    d.card(570, 224, 300, 65, t("Stopped → authorize retry", "确认停止 → 授权重试"), [t("Return claims, record reason", "核清资源，登记原因")])
    d.arrow("M224 157H262"); d.arrow("M514 157H540V90H567")
    d.arrow("M540 157V174H567"); d.arrow("M540 174V257H567"); d.save()

    d = Diagram(lang, "roles", 264, t("Who owns each decision?", "每个决定由谁负责？"),
                t("GPT defines acceptance, Codex coordinates, a permitted worker implements, and an independent GPT reviews.",
                  "GPT 定义验收条件，Codex 协调，获授权执行者实现，独立 GPT 签收。"))
    d.card(30, 68, 192, 126, "GPT", [t("Define the goal", "明确目标"), t("Set observable", "写清可观察的"), t("acceptance criteria", "验收条件")])
    d.card(248, 68, 192, 126, "Codex", [t("Split and route work", "拆解和调度任务"), t("Review code", "审查代码"), t("Collect evidence", "汇总证据")], True)
    d.card(466, 68, 192, 126, t("Executor", "执行者"), [t("Implement and test", "实现与测试"), t("Codex CLI today", "现有端为 Codex CLI"), t("Devin planned", "Devin 待接入")])
    d.card(684, 68, 186, 126, t("Reviewing GPT", "独立 GPT"), [t("Read frozen files", "检查冻结文件"), t("Return acceptance", "返回签收"), t("or request changes", "或要求修改")])
    for x in (222, 440, 658):
        d.arrow(f"M{x} 131h23")
    d.text(30, 232, t("GPT handoffs use files. Use distinct owner IDs for planning and independent review in a managed plan.",
                        "GPT 通过文件交接。若受管计划包含规划步骤，规划与独立验收须使用不同的负责人标识。"), 15)
    d.save()


if __name__ == "__main__":
    for language in ("en", "zh"):
        diagrams(language)
