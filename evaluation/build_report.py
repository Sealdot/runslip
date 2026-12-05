"""Rebuild the paired simulation, routing scorecards and both Markdown reports."""

import hashlib
import json
import subprocess
import sys
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "evaluation/results"
BASE = "479030d2716d1dbffb7042edc806b970de9d9bdd"


def run(script, *args):
    return json.loads(subprocess.check_output([sys.executable, "-S", str(ROOT / "evaluation" / script), *args]))


def save_json(name, data):
    (RESULTS / name).write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def chart(path, title, unit, legends, rows, ticks):
    """Grouped bars on a common zero-based scale. Each label carries its observed value."""
    height = 132 + len(rows) * 59
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="840" height="{height}" viewBox="0 0 840 {height}" role="img" aria-labelledby="title">',
           f'<title id="title">{escape(title)} · {escape(unit)}</title>',
           f'<rect width="840" height="{height}" rx="14" fill="#f3f6f2"/>',
           '<g font-family="Inter,system-ui, sans-serif" fill="#173e36">']
    def label(x, y, val, size=15, bold=450):
        svg.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{bold}">{escape(str(val))}</text>')
    label(24, 38, title, 23, 680)
    colors = ("#697e78", "#18745d")
    for i, item in enumerate(legends):
        x = 24 + i * 209
        svg.append(f'<rect x="{x}" y="56" width="16" height="12" fill="{colors[i]}"/>')
        label(x + 23, 68, item)
    label(540, 68, unit)
    left, scale = 168, 550 / ticks[-1]
    for i, (name, series) in enumerate(rows):
        y = 98 + 59 * i
        label(24, y + 20, name, 16)
        for j, (amount, display) in enumerate(series):
            width = amount * scale
            svg.append(f'<rect x="{left}" y="{y + j * 20}" width="{width:.2f}" height="13" fill="{colors[j]}"/>')
            label(left + width + 6, y + j * 20 + 12, display, 13)
    bottom = 98 + 59 * len(rows)
    svg.append(f'<path d="M{left} {bottom}h550" stroke="#7d938a"/>')
    for tick in ticks:
        x = left + scale * tick
        svg.append(f'<path d="M{x} {bottom}v5" stroke="#7d938a"/>')
        label(x - 4, bottom + 21, tick, 13)
    path.write_text("\n".join(svg + ["</g></svg>", ""]), encoding="utf-8")


def reports(lang, routes, model, unique):
    def t(en, zh):
        return en if lang == "en" else zh
    assets = ROOT / "docs/assets" / lang
    assets.mkdir(exist_ok=True, parents=True)
    names = {"standard": t("Standard", "常规"), "busy": t("Busy", "繁忙"), "small": t("Small batch", "小批量"),
             "slow-entry": t("Slow entry", "慢录入")}
    money_rows, table = [], []
    for slug, result in model["scenarios"].items():
        s = result["summary"]
        a, b = (s["mean_manual_minutes_per_batch"], s["mean_runslip_minutes_per_batch"])
        count = result["scenario"]["tasks"]
        money_rows.append((names[slug], [(a, f"{a:.2f}"), (b, f"{b:.2f}")]))
        table.append(f"| {names[slug]} | {count} | {a:.2f} | {b:.2f} | {b-a:+.2f} |")
    chart(assets / "minutes.svg", t("Coordination time in paired simulation", "配对模拟中的人工协调用时"),
          t("Mean minutes per batch", "每批平均分钟数"), [t("Manual workflow", "人工流程"), "RunSlip"],
          money_rows, [0, 50, 100, 150, 200])
    groups = routes["groups"]
    route_rows, counts = [], []
    labels = {"development": t("Development", "开发组"), "held-out": t("Held-out", "保留组"), "shadow": t("Fictional shadow", "虚构影子组")}
    for split, name in labels.items():
        g = groups[split]
        n = g["total"]
        route_rows.append((name, [(g[key] * 100 / n, f"{g[key]}/{n}") for key in ("fixed_hits", "allowed_hits")]))
        counts.append(f"| {name} | {n} | {g['allowed_hits']} | {g['reasons_correct']} | {g['fixed_hits']} | "
                      f"{g['hard_violations']} / {g['fixed_violations']} | {g['manual']} / {g['hold']} |")
    chart(assets / "routing.svg", t("Decisions inside the labelled allowed set", "路由结果命中标注允许集合"),
          t("Share of cases (%)", "组内占比（%）"), [t("Fixed endpoint", "固定单端"), t("RunSlip policy", "RunSlip 策略")],
          route_rows, [0, 25, 50, 75, 100])
    all_cases = groups["all"]
    lines = [
        t("# RunSlip evaluation", "# RunSlip 评测报告"), "",
        t("The offline policy selected an allowed outcome on ", "离线策略命中允许结果的记录为 ")
        + f"**{all_cases['allowed_hits']}/{all_cases['total']}**"
        + t(f" labelled cases ({unique} distinct plan, snapshot and clock combinations). The paired cost model saves time in two scenarios and costs time in two.",
            f"（按计划、快照和时钟去重后为 {unique} 种输入）。配对成本模型在两个场景节时，在另两个场景增加用时。"), "",
        t("## Routing replay", "## 路由回放"), "",
        t("The fixed baseline always selects example-cli. The policy can select a worker, hand over a packet or hold. Labels and inputs are synthetic. The splits overlap. These are rule checks on this corpus.",
          "固定单端基线始终选择 example-cli。策略可选执行端、转人工或暂停。输入与标注均为虚构，各组有重合。结果衡量这组用例的规则覆盖。"), "",
        f"![{t('Allowed outcomes by split','各组允许集合命中')}](../../docs/assets/{lang}/routing.svg)", "",
        t("| Split | Labels | Allowed | Reason matches | Fixed hits | Violations, policy / fixed | Manual / hold |",
          "| 分组 | 标注条数 | 允许命中 | 理由命中 | 固定端命中 | 违规，策略／固定端 | 人工／暂停 |"),
        "|---|---:|---:|---:|---:|---:|---:|", *counts, "",
        t("## Paired coordination model", "## 配对协调成本模型"), "",
        t("Seed 42. Five batches per scenario. Each pair uses the same milestones, handoffs and interruptions. The first batch includes setup. Slow entry costs 42 seconds per extra entry, compared with 15 seconds in the standard scenario.",
          "随机种子为 42，每场景 5 批。每一对流程共享任务、交接和中断，首批计入设置成本。慢录入将每次额外录入从常规场景的 15 秒延长到 42 秒。"), "",
        f"![{t('Paired model time','配对场景用时')}](../../docs/assets/{lang}/minutes.svg)", "",
        t("| Scenario | Tasks/batch | Manual min | RunSlip min | Difference |", "| 场景 | 每批任务 | 人工流程分/批 | RunSlip 分/批 | 差值 |"),
        "|---|---:|---:|---:|---:|", *table, "",
        t("## Tool calls and human evidence", "## 真实工具调用与真人证据"), "",
        t("The v0.1.0 release records two Codex CLI runs and two operator-mediated GPT reviews. The v0.1.1 hosted Apple Silicon run observed simulator boot and return. The Intel/iOS 26.2 follow-up remains open.",
          "v0.1.0 发行记录包含两次真实 Codex CLI 执行、两次人工传递的 GPT 验收。v0.1.1 托管 Apple Silicon 实测了模拟器开机与归还，Intel／iOS 26.2 的问题仍在跟进。")
        + " [v0.1.0](https://github.com/Sealdot/runslip/releases/tag/v0.1.0) · [Apple Silicon](https://github.com/Sealdot/runslip/actions/runs/47111021015) · [Intel](https://github.com/Sealdot/runslip/issues/1)", "",
        t("Current tool observations cover metadata reads only. No second-provider task or human timing is recorded in this candidate. Human pilot n = 0. There is no estimate of user time savings or comprehension speed.",
          "本候选的真实供应商核验仅覆盖元数据读取。第二端项目任务与真人用时暂无记录。真人试点人数为 0，实际节时和理解速度待测。")
        + f" [{t('Tool observations','工具核验')}]({'tools.en.md' if lang == 'en' else 'tools.zh.md'}) · [{t('Walkthrough','走读记录')}]({'walkthrough.en.md' if lang == 'en' else 'walkthrough.zh.md'})", "",
        t("## Version and reproduction", "## 版本与复现"), "",
        t("Review base", "审阅基线") + f" `{BASE[:7]}` · " + t("routing policy", "路由策略") + f" `{routes['policy']}` · v0.1.1 `dddaa43`", "",
        t("Run from the source directory with Python 3.9+.", "在源码目录使用 Python 3.9 或更新版本执行。"), "",
        "```sh", "python3 -S evaluation/build_report.py", "python3 -S -m unittest discover -s tests -v", "```", "",
        t("[Raw decisions](routes.json) · [Raw paired batches and action costs](simulation.json) · [Input and engine hashes](inputs.json) · [Fixed labels](../route-cases.json) · [v0.1.1 contract](../baseline-v0.1.1.json) · [Regression log](regression.txt)",
          "[路由逐题原始数据](routes.json) · [配对逐批数据与动作成本](simulation.json) · [输入与引擎指纹](inputs.json) · [冻结标注](../route-cases.json) · [v0.1.1 基线合同](../baseline-v0.1.1.json) · [回归记录](regression.txt)"), ""]
    (RESULTS / ("report." + lang + ".md")).write_text("\n".join(lines), encoding="utf-8")


def main():
    RESULTS.mkdir(parents=True, exist_ok=True)
    routes = run("route_benchmark.py")
    model = run("coordination_model.py", "--seed", "42", "--batches", "5")
    cases = json.loads((ROOT / "evaluation/route-cases.json").read_text(encoding="utf-8"))
    unique = len({(r["input_digest"], c.get("at", "2026-12-04T03:00:10Z")) for r, c in zip(routes["cases"], cases)})
    files = ["examples/route-plan.json", "examples/capabilities.json", "evaluation/route-cases.json",
             "capabilities.py", "route_policy.py", "evaluation/coordination_model.py", "evaluation/route_benchmark.py",
             "evaluation/baseline-v0.1.1.json"]
    hashes = {name: hashlib.sha256((ROOT / name).read_bytes().replace(b"\r\n", b"\n")).hexdigest() for name in files}
    save_json("inputs.json", dict(review_base=BASE, seed=42, batches_per_scenario=5, canonical_case_digest=routes["case_set_digest"],
                                  unique_plan_snapshot_clock=unique, sha256_lf=hashes))
    save_json("routes.json", routes)
    save_json("simulation.json", model)
    for lang in ("en", "zh"):
        reports(lang, routes, model, unique)


if __name__ == "__main__":
    main()
