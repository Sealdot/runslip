"""Terminal views and a local, point-in-time queue report."""

import os
import sqlite3
import tempfile
import unicodedata
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from runqueue import print_json, replay


REASONS = {
    "verified_access": ("access checks passed", "通过访问核验"),
    "supported_effort": ("native effort available", "原生档位可用"),
    "approved_effort_fallback": ("approved lower preference", "命中已批准的备选档位"),
    "manual_handoff": ("send the review packet", "人工传递审阅包"),
    "snapshot_stale": ("snapshot outside its validity window", "快照不在有效期内"),
    "account_scope_mismatch": ("account outside approved scope", "账户超出批准范围"),
    "endpoint_unverified": ("installation unverified", "安装状态未核实"),
    "endpoint_missing": ("endpoint missing from inventory", "清单中没有该执行端"),
    "ownership_unresolved": ("run or resource owner unresolved", "执行或资源归属待核对"),
    "action_denied": ("action outside scope", "动作超出范围"),
    "workspace_write_denied": ("workspace write unavailable", "工作区写入不可用"),
    "egress_denied": ("data destination outside scope", "数据目的地超出范围"),
    "budget_unapproved": ("billing or cost outside approval", "计费方式或成本未经批准"),
    "plan_budget_exceeded": ("remaining plan budget too low", "计划剩余预算不足"),
    "foreground_denied": ("foreground use prohibited", "禁止占用前台"),
    "headless_unknown": ("background operation unverified", "后台运行能力未核实"),
    "entitlement_unverified": ("sign-in unverified", "登录权益未核实"),
    "quota_unavailable": ("quota unavailable or expired", "额度不可用或已过期"),
    "model_unverified": ("requested model or pin unverified", "指定模型或锁定能力未核实"),
    "required_effort_unsupported": ("requested effort unavailable", "所需推理档不可用"),
    "dependency_on_hold": ("a prerequisite is on hold", "前置步骤已暂停"),
}


def display_options(parser):
    parser.add_argument("--format", choices=("json", "text"), default="json", help="output format (default: json)")
    parser.add_argument("--lang", choices=("en", "zh"), default="en", help="language of text output")


def clean(value):
    return "".join(c if unicodedata.category(c) not in ("Cc", "Cf", "Zl", "Zp") else " " for c in str(value))


class View:
    def __init__(self, lang):
        self.lang = lang
        self.lines = []

    def t(self, en, zh):
        return zh if self.lang == "zh" else en

    def line(self, value):
        self.lines.append(clean(value))

    def field(self, en, zh, value):
        self.line(f"  {self.t(en, zh)}  {value}")

    def items(self, values):
        return ", ".join(map(str, values)) or self.t("none", "无")

    def resources(self, claims):
        self.field("Resource claims", "资源占用", self.items(f"{k} → {v}" for k, v in claims.items()))

    def fact(self, value, key):
        raw = value.get("value")
        if raw is None:
            shown = "?"
        elif isinstance(raw, bool):
            shown = self.t("yes", "是") if raw else self.t("no", "否")
        elif key == "models":
            shown = self.items(f"{k} ({self.items(v)})" for k, v in raw.items())
        elif key == "quota":
            shown = f"{raw['remaining']} {raw['unit']} / {raw['window_seconds']}s"
            if raw["reset_at"]:
                shown += " · " + self.t("reset ", "重置 ") + raw["reset_at"]
        else:
            shown = str(raw)
        states = dict(verified="已核验", declared="已声明", unknown="未知", stale="过期", unsupported="不支持")
        state = self.t(value["state"], states[value["state"]])
        conflict = self.t(" · conflicting sources", " · 来源冲突") if value["conflict"] else ""
        return f"{shown} [{state} · {value['source']}{conflict}]"

    def doctor(self, data):
        from capabilities import has_fixture_facts
        self.line(self.t("Tool inventory", "工具清单") + " · " + data["inventory"]["snapshot_id"])
        if has_fixture_facts(data["inventory"]):
            self.line(self.t("Includes fictional observations", "包含虚构的能力观察"))
        for ep in data["inventory"]["endpoints"]:
            name = ep["endpoint_id"]
            facts = data["effective"][name]
            meta = data.get("codex_metadata") if name == "codex-cli" else None
            direct = {"signed_in": "account/read", "quota": "account/rateLimits/read", "models": "model/list"}
            self.line(f"{name}  [{ep['mode']}]")
            self.field("Account scope", "账户范围", ep["account_scope"] or self.t("unbound", "未绑定"))
            for key, en, zh in (("installed", "Installed", "已安装"), ("signed_in", "Sign-in", "登录"),
                                ("billing", "Billing", "计费方式"), ("quota", "Remaining quota", "剩余额度"),
                                ("models", "Models / native effort", "模型／原生推理档位")):
                if meta and key in direct and meta["methods"][direct[key]]["state"] == "observed":
                    continue
                fact = facts.get(key, dict(value=None, state="unknown", source="local", conflict=False))
                self.field(en, zh, self.fact(fact, key))
            if meta:
                self.metadata(meta)

    def metadata(self, meta):
        self.line(self.t("Codex metadata observed at ", "Codex 元数据观察时间 ") + meta["observed_at"])
        for method, obs in meta["methods"].items():
            if obs["state"] == "unknown":
                self.line("  " + method + "  " + self.t("unknown", "未知"))
                continue
            v = obs["value"]
            if method == "account/read":
                if not v["signed_in"]:
                    self.line("  account/read  " + self.t("signed out", "未登录"))
                else:
                    self.field("Account / plan [account/read]", "账户／套餐 [account/read]",
                               f"{v['account_type']} / {v['plan'] or '?'}")
            elif method == "model/list":
                for name, efforts in v["models"].items():
                    self.field("Model [model/list]", "模型 [model/list]", f"{name}  {self.items(efforts)}")
                if not v["models"]:
                    self.line("  model/list  " + self.t("empty page", "此页为空"))
                if v["more_pages"]:
                    self.line("  " + self.t("More catalog pages available", "目录还有后续页"))
            else:
                for window, obs in v.items():
                    self.field(f"Quota {window} [account/rateLimits/read]", f"额度 {window} [account/rateLimits/read]",
                               f"{obs['remaining_percent']}% / {obs['window_minutes'] or '?'} min · "
                               + self.t("reset (Unix) ", "重置时间（Unix） ") + str(obs["reset_unix"] or "?"))

    def choice(self, selected):
        name = selected["endpoint_id"]
        return f"{name} [{selected['mode']}] · {selected['account_scope']} · " + " / ".join(
            (selected["model"] or "—", selected["effort"] or "—"))

    def reasons(self, codes):
        return self.items(self.t(*REASONS.get(code, (code, code))) for code in codes)

    def route(self, data):
        state = self.t(data["decision"].upper(), "可选路" if data["decision"] == "ready" else "暂停")
        self.line(self.t("Route preview", "路由预览") + f" · {data['project_id']} · {state}")
        if data["uses_fixture_facts"]:
            self.line(self.t("Offline replay with fictional capability facts", "离线回放，使用虚构的能力数据"))
        for s in data["steps"]:
            verdict = self.t(s["decision"].upper(), {"select": "已选择", "hold": "暂停", "manual": "人工交接"}[s["decision"]])
            self.line(f"{s['step']}  {verdict}  {s['owner']} ({s['role']})")
            self.field("Depends on", "依赖", self.items(s["depends_on"]))
            if s["selected"]:
                self.field("Endpoint · account · model / effort", "执行端 · 账户 · 模型／推理档", self.choice(s["selected"]))
            self.field("Reason", "理由", self.reasons(s["reason_codes"]))
            if "ranked_by" in s:
                ranking = dict(effort=("preferred effort", "首选推理档"), priority=("endpoint priority", "端点优先级"),
                               cost=("incremental cost", "增量费用"), wait=("estimated wait", "预计等待"),
                               id=("stable endpoint ID", "稳定端点标识"))
                self.field("First advantage over backup", "优先于备用端的理由", self.t(*ranking[s["ranked_by"]]))
            self.field("Alternates", "备用执行端", self.items(self.choice(c) for c in s["alternatives"]))
            self.field("Excluded", "排除原因", self.items(f"{k} ({self.reasons(v)})" for k, v in s["excluded"].items()))
        budget, b = data["budget"], data["boundary"]
        self.field("Budget (minor units)", "预算（最小货币单位）",
                   f"{data['cost_minor']} / {budget['cap_minor']} {budget['currency']} · " + self.items(budget["kinds"]))
        self.field("Requested resources", "申请资源", self.items(b["resources"]))
        self.field("Approval", "审批", self.t("preview only", "仅预览"))
        self.field("Plan digest", "计划摘要", data["plan_digest"])

    def phase(self, project):
        phases = dict(queued="排队", working="执行中", changes="要求修改", blocked="中断待核对", review="待审",
                      accepted="已签收", complete="已完成")
        return self.t(project, phases.get(project, project))

    def demo_event(self, event, state):
        actions = dict(plan=("queued", "入队"), start=("started", "开工"), acquire=("claimed resource", "占用资源"),
                       release=("returned resource", "归还资源"), submit=("submitted", "提交候选"),
                       review=("review decision", "审阅决定"), handoff=("handed off", "交接"))
        name = event["project"]
        label = self.t(*actions[event["type"]])
        phase = self.phase(state.projects[name]["phase"])
        return (f"{name} · {label} · {phase}   " + self.t("head ", "队首 ") + (state.head() or "—")
                + "   " + self.t("resources ", "资源 ") + self.items(state.resources))

    def queue(self, data):
        self.line(self.t("Queue head", "当前队首") + "  " + (data["head"] or self.t("none", "无")))
        if "projects" in data:
            for name, p in data["projects"].items():
                self.line(f"{name}  {self.phase(p['phase'])}")
                self.field("Worker / reviewer", "执行者／审阅者", f"{p['worker'] or '—'} / {p['reviewer']}")
                if p["phase"] == "blocked" and p.get("reason"):
                    self.field("Interruption", "中断原因", p["reason"])
                if p["phase"] == "queued" and name != data["head"]:
                    self.field("Waiting for head", "等待队首", data["head"])
                if p.get("submission"):
                    sub = p["submission"]
                    self.field("Submission / candidate", "送审号／候选", f"{sub['id']} / {sub['candidate']}")
        else:
            self.field("Phase / owner", "阶段／责任人", f"{self.phase(data['phase'])} / {data['owner'] or '—'}")
            self.field("Queued", "排队中", self.items(data["queued"]))
            self.field("Accepted", "已签收", self.items(data["accepted"]))
        self.resources(data["resources"])

    def managed(self, name, data):
        p, a = data["project"], data["approval"]
        self.line(f"{name}  {self.phase(p['phase'])}  · " + self.t("head ", "队首 ") + (data["head"] or "—"))
        self.field("Reviewer", "审阅者", p["reviewer"])
        if a:
            if a["revoked"]:
                label = self.t("revoked", "已撤销")
            elif a["effective"]:
                label = self.t("active", "生效")
            else:
                label = self.t("outside validity window", "不在有效期内")
            self.field("Approval", "审批", f"{label} · r{a['revision']} · {a['approver']} · {a['source']}")
            self.field("Expires / digest", "到期／摘要", f"{a['expires']} / {a['digest']}")
        else:
            self.field("Approval", "审批", self.t("missing", "未批准"))
        self.resources(data["resources"])
        self.field("Extra attempts granted", "追加尝试", len(data["attempt_grants"]))
        for binding in data["bindings"]:
            self.line(f"  #{binding['attempt']} {binding['step']} · {binding['owner']} → {self.choice(binding['selected'])}")
            self.field("Dispatch / receipt", "派单号／回执", f"{binding['dispatch_id']} / {binding['receipt_hash'] or '—'}")


def report(args):
    from managed_routes import enrolled, project_status
    instant = datetime.now(timezone.utc)
    view = View(args.lang)
    view.line(view.t("RunSlip local run report", "RunSlip 本地运行报告"))
    view.line(instant.isoformat(timespec="seconds"))
    db_uri = Path(args.db).expanduser().resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(db_uri, uri=True)) as db:
        db.execute("BEGIN")
        state = replay(db)
        view.queue(state.snapshot())
        if enrolled(db):
            view.line("")
            view.line(view.t("Managed offline approvals and receipts", "受管离线审批与回执"))
            for name in state.projects:
                view.managed(name, project_status(db, name, state, instant))
        view.field("Recorded events", "账本事件数", db.execute("SELECT COUNT(*) FROM events").fetchone()[0])
    body = "\n".join(view.lines) + "\n"
    if args.out:
        target = Path(args.out).expanduser()
        # Publish a complete new file without clobbering another exporter or the ledger.
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as f:
            staged = Path(f.name)
        try:
            staged.write_text(body, encoding="utf-8")
            os.link(staged, target)
        finally:
            staged.unlink()
        return str(target)
    return body.rstrip("\n")


def output(args, data):
    if args.action == "run-report":
        print(data)
    elif getattr(args, "format", "json") == "json":
        print_json(data)
    else:
        view = View(args.lang)
        if args.action == "route-status":
            view.managed(args.project, data)
        else:
            {"doctor": view.doctor, "route-preview": view.route, "status": view.queue}[args.action](data)
        print("\n".join(view.lines))


def add_commands(commands):
    p = commands.add_parser("run-report", help="export a read-only, plain-text snapshot of an existing ledger")
    p.add_argument("--out", help="new UTF-8 text file (default: stdout)")
    p.add_argument("--lang", choices=("en", "zh"), default="en")
    p.set_defaults(offline_handler=report)
