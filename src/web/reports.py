"""本地双人审核队列（分析师 / 负责人）：管理草稿提交、退回与归档；智能体运行记录绝不能替代人工审批权限。"""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import sqlite3
import uuid

ANALYST = "analyst"
LEAD = "lead"
NAMES = {ANALYST: "林晓 · 研发情报分析师", LEAD: "周宁 · 研发战略负责人"}


class Conflict(ValueError):
    """The user needs to reload a stale task."""


def require(role, allowed):
    if role != allowed:
        raise PermissionError("当前角色无权执行此操作")


def now():
    return datetime.now(timezone.utc).isoformat()


class Reports:
    def __init__(self, path):
        self.path = path
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS report_versions(
                    task TEXT NOT NULL, version INTEGER NOT NULL, run TEXT UNIQUE NOT NULL,
                    title TEXT NOT NULL, status TEXT NOT NULL, snapshot TEXT NOT NULL,
                    note TEXT NOT NULL DEFAULT '', comment TEXT NOT NULL DEFAULT '',
                    updated TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(task, version));
                CREATE TABLE IF NOT EXISTS report_events(
                    seq INTEGER PRIMARY KEY, task TEXT NOT NULL, version INTEGER NOT NULL,
                    actor TEXT NOT NULL, action TEXT NOT NULL, at TEXT NOT NULL,
                    detail TEXT NOT NULL, checked TEXT NOT NULL);
            """)

    @contextmanager
    def connect(self, write=False):
        db = sqlite3.connect(self.path, timeout=8)
        db.row_factory = sqlite3.Row
        try:
            with db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db
        finally:
            db.close()

    @staticmethod
    def current(db, task):
        row = db.execute("SELECT * FROM report_versions WHERE task=? ORDER BY version DESC LIMIT 1",
                         (task,)).fetchone()
        if not row:
            raise ValueError("未找到调研任务")
        return row

    @staticmethod
    def check(row, expected, states):
        if (row["status"] not in states or row["version"] != expected.get("version")
                or row["revision"] != expected.get("revision")):
            raise Conflict("版本或状态已变化，请从任务中心重新打开")

    def queue(self, role):
        # A manager can see submitted history but cannot discover an unsubmitted draft.
        where = "status <> 'draft'" if role == LEAD else "1"
        with self.connect() as db:
            rows = db.execute(f"""SELECT task,title,version,status,updated,comment FROM
                (SELECT *, row_number() OVER(PARTITION BY task ORDER BY version DESC) AS idx
                 FROM report_versions WHERE {where}) WHERE idx=1 ORDER BY updated DESC""")
            return [dict(row) for row in rows]

    def load(self, role, task, version=None):
        with self.connect() as db:
            rows = db.execute("""SELECT task,title,version,revision,status,note,comment,updated,run,
                    json_extract(snapshot,'$.research.total.trials') AS trials,
                    json_extract(snapshot,'$.research.regions.china') AS china,
                    json_extract(snapshot,'$.research.regions.joint') AS joint,
                    json_extract(snapshot,'$.original_query') AS question
                FROM report_versions WHERE task=? AND (?='analyst' OR status!='draft')
                ORDER BY version""", (task, role)).fetchall()
            if not rows:
                raise PermissionError("当前角色没有可查看的版本")
            version = version or rows[-1]["version"]
            selected = next((dict(r) for r in rows if r["version"] == version), None)
            if not selected:
                raise PermissionError("该版本不可见")
            state = json.loads(db.execute("SELECT snapshot FROM report_versions WHERE run=?",
                                          (selected["run"],)).fetchone()[0])
            events = db.execute("""SELECT * FROM report_events WHERE task=? AND version<=?
                                   ORDER BY seq""", (task, version))
            state["review_status"] = selected["status"]
            state["work"] = dict(selected, latest=rows[-1]["version"],
                                 versions=[dict(r) for r in rows],
                                 events=[dict(e) for e in events])
            return state

    def context(self, role, parent):
        require(role, ANALYST)
        with self.connect() as db:
            row = self.current(db, parent["task"])
            self.check(row, parent, ("returned",))
            return json.loads(row["snapshot"])["research"]["scope"]

    @staticmethod
    def log(db, task, version, role, action, stamp, detail="", checks=()):
        db.execute("""INSERT INTO report_events(task,version,actor,action,at,detail,checked)
                      VALUES (?,?,?,?,?,?,?)""",
                   (task, version, NAMES[role], action, stamp, detail, json.dumps(checks)))

    def create(self, role, state, parent=None):
        require(role, ANALYST)
        if state.status != "completed" or state.review_status != "draft":
            raise ValueError("仅能保存已完成的 AI 调研")
        task, version, title = uuid.uuid4().hex, 1, state.original_query
        with self.connect(True) as db:
            if parent:
                task = parent["task"]
                row = self.current(db, task)
                self.check(row, parent, ("returned",))
                title, version = row["title"], row["version"] + 1
                scope = json.loads(row["snapshot"])["research"]["scope"]
                if any(scope[k] != state.research["scope"][k] for k in ("target", "disease")):
                    raise ValueError("补充调研需保持原靶点和疾病，其他主题请新建调研")
            stamp = now()
            db.execute("""INSERT INTO report_versions(task,version,run,title,status,snapshot,updated)
                          VALUES(?,?,?,?,'draft',?,?)""",
                       (task, version, state.run_id, title, json.dumps(state.to_dict(), ensure_ascii=False), stamp))
            self.log(db, task, version, role, "revise" if parent else "create", stamp, state.original_query)
        return self.load(role, task, version)

    def act(self, role, data):
        action, task = data.get("action"), data["task"]
        if action not in ("save", "submit", "return", "approve"):
            raise ValueError("未知操作")
        writing = action in ("save", "submit")
        require(role, ANALYST if writing else LEAD)
        text = data.get("text", "").strip()
        if len(text) > 3000 or (not text and action != "save"):
            raise ValueError("请填写 1 至 3000 字的意见")
        with self.connect(True) as db:
            row = self.current(db, task)
            self.check(row, data, ("draft",) if writing else ("submitted",))
            checked = data.get("checked", [])
            items = json.loads(row["snapshot"])["hitl"]["review_checklist"]
            if not isinstance(checked, list) or any(type(i) is not int or i not in range(len(items)) for i in checked):
                raise ValueError("核查项无效")
            if action == "approve" and sorted(checked) != list(range(len(items))):
                raise ValueError("请先完成全部证据核查")
            status = {"save": "draft", "submit": "submitted", "return": "returned", "approve": "archived"}[action]
            stamp = now()
            db.execute("""UPDATE report_versions SET status=?,note=?,comment=?,updated=?,
                       revision=revision+1 WHERE task=? AND version=?""",
                       (status, text if writing else row["note"], "" if writing else text,
                        stamp, task, row["version"]))
            self.log(db, task, row["version"], role, action, stamp, text, checked)
        return self.load(role, task, row["version"])
