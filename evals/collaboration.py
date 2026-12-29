"""在临时本地工作区复现“分析师提交 → 负责人审批”双角色协作流程的评测。"""
import json
from tempfile import TemporaryDirectory
from pathlib import Path
from src.web.reports import Reports, ANALYST, LEAD, Conflict
from src.agents.research import ResearchWorkflow


def denied(error, fn, *args):
    try:
        fn(*args)
    except error:
        return True
    return False


def evaluate():
    checks = []

    def check(case, result):
        checks.append({"case": case, "ok": bool(result)})

    with TemporaryDirectory() as folder:
        path = Path(folder) / "roles.db"
        flow = ResearchWorkflow(db_path=path)
        store = Reports(path)
        first = flow.run("KRAS 全球与中国近三年", provider="mock")
        a = store.create(ANALYST, first)["work"]
        key = a["task"]
        check("负责人无法读取草稿", not store.queue(LEAD) and denied(PermissionError, store.load, LEAD, key))
        check("负责人无法提交", denied(PermissionError, store.act, LEAD, dict(a, action="submit", text="越权")))
        saved = store.act(ANALYST, dict(a, action="save", text="草稿"))["work"]
        check("旧标签页不能覆盖保存", denied(Conflict, store.act, ANALYST, dict(a, action="save", text="过期")))
        sub = store.act(ANALYST, dict(saved, action="submit", text="全球平稳，中国参与增加"))["work"]
        check("提交进入负责人队列", store.queue(LEAD)[0]["status"] == "submitted")
        approve = dict(sub, action="approve", text="确认", checked=[0, 1, 2])
        check("禁止自己审核", denied(PermissionError, store.act, ANALYST, approve))
        check("通过前必须完成核查", denied(ValueError, store.act, LEAD, dict(approve, checked=[0])))
        check("退回必须有意见", denied(ValueError, store.act, LEAD, dict(sub, action="return", text=" ")))
        ret = store.act(LEAD, dict(sub, action="return", text="只看 II 和 III 期"))["work"]
        check("退回后不能重复决策", denied(Conflict, store.act, LEAD, approve))
        scope = store.context(ANALYST, ret)
        bad = flow.run("KRAS 市场份额", base_scope=scope, provider="mock")
        check("失败不产生版本", denied(ValueError, store.create, ANALYST, bad, ret)
              and store.queue(ANALYST)[0]["version"] == 1)
        flow.run("EGFR 2024", provider="mock", owner=ANALYST, session="other")
        second = flow.run("只看 II 和 III 期", provider="mock", base_scope=scope)
        v2 = store.create(ANALYST, second, ret)["work"]
        check("补查继承退回版范围并隔离草稿", v2["version"] == 2 and v2["trials"] == 40
              and v2["china"] == 18 and store.load(LEAD, key)["work"]["version"] == 1)
        check("禁止重复派生同一版本", denied(Conflict, store.create, ANALYST, second, ret))
        sub2 = store.act(ANALYST, dict(v2, action="submit", text="已按要求补查"))["work"]
        approved = store.act(LEAD, dict(sub2, action="approve", text="核查通过", checked=[0, 1, 2]))
        check("正式归档后只读", approved["work"]["status"] == "archived" and
              denied(Conflict, store.act, ANALYST, dict(approved["work"], action="save", text="覆盖")))
        reopened = Reports(path)
        original = reopened.load(LEAD, key, 1)
        latest = reopened.load(ANALYST, key)
        check("重开可追溯两版证据和流转记录", original["research"] == json.loads(json.dumps(first.research)) and
              original["work"]["status"] == "returned" and latest["work"]["status"] == "archived"
              and [x["action"] for x in latest["work"]["events"]] ==
              ["create", "save", "submit", "return", "revise", "submit", "approve"])
    return dict(passed=sum(d["ok"] for d in checks), total=len(checks), checks=checks)
