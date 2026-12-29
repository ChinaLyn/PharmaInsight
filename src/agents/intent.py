"""受约束的意图解析器：把自然语言筛选条件解析为标准白名单字段，绝不将未解析的筛选表达式直接拼进 SQL。"""

import re
from src.data_pipeline.sync_research import DISEASES, YEARS
from src.tools.research import PATTERNS, source_for


class Clarify(ValueError):
    def __init__(self, reason, choices=()):
        super().__init__(reason)
        self.choices = list(choices)


STATUS = {
    "尚未招募": "NOT_YET_RECRUITING",
    "尚未开始招募": "NOT_YET_RECRUITING",
    "正在招募": "RECRUITING",
    "未开始招募": "NOT_YET_RECRUITING",
    "招募中": "RECRUITING",
    "已完成": "COMPLETED",
    "完成": "COMPLETED",
    "终止": "TERMINATED",
    "暂停": "SUSPENDED",
    "撤回": "WITHDRAWN",
}
NEG = r"排除|不包括|不包含|不考虑|不含|去掉|剔除|除了?|不要|不看|不纳入"
PHASE = re.compile(
    r"(?<![A-Z0-9])(III|II|IV|I|[1234一二三四])(?=\s*(?:期|和|、|/|与|或|$))"
)
NUM = dict(zip("I II III IV 一 二 三 四".split(), "12341234"))


def constraints(q, original, old):
    last = YEARS[-1]
    if re.search(
        "未识别|不确定分期|不限年份以外|或许|每个月|近半年|近几年|最近几年|近年来|过去几年|近年(?!度)|去年同期",
        q,
    ):
        raise Clarify("请指定具体的完整年份或分期，例如近三年。")
    q = re.sub(r"过去([一二两三四五1-5])年", r"近\1年", q)
    q = (
        re.sub(r"(?:不包括|不含|排除)\s*I\s*/\s*II\s*(?:期)?混合分期", "排除 I 期", q)
        if re.search(r"仅纳入\s*II期|只看\s*II期", q)
        else q
    )
    years = list(
        old.get("years") or range(old.get("start", YEARS[0]), old.get("end", last) + 1)
    )
    found = [int(x) for x in re.findall(r"20\d{2}", q)]
    span = re.search(r"近([一二两三四五六七八九十0-9]+)年", q)
    if (
        re.search(r"19\d{2}|21\d{2}|\d{4}年之前", q)
        or "今年" in q
        or any(y not in YEARS for y in found)
    ):
        raise ValueError(f"当前数据覆盖 {YEARS[0]}–{last} 年，请调整时间。")
    if re.search(
        r"个月|季度|上半年|下半年|去年|前年|\d月|年以[前后]|年[前后]|年起|年以[来降]|至今",
        q,
    ):
        raise Clarify("仅支持完整年度，请指定年份或连续年度范围。")
    if span and found:
        raise Clarify("同时出现相对和绝对年份，请保留一种时间条件。")
    if span:
        word = span[1].replace("两", "二")
        n = int(word) if word.isdigit() else "一二三四五六七八九十".find(word) + 1
        if not 1 <= n <= len(YEARS):
            raise ValueError("年数超出可用范围。")
        years = list(YEARS[-n:])
    if found:
        if re.search(r"20\d\d年?\s*(?:到|至|[-–—~])\s*20", q):
            if len(found) != 2 or found[0] > found[1]:
                raise Clarify("请用起止年份指定一个连续区间。")
            years = list(range(found[0], found[1] + 1))
        else:
            years = sorted(set(found))
    if re.search(
        r"(?:排除|不看|不含|除)\s*(?:20\d\d|中国|国内|突变)|非突变|野生型|仅限中国|排除.*混合",
        q,
    ):
        raise Clarify("暂不能执行该排除或限定条件，请明确所需年份、分期或登记状态。")
    if re.search(
        r"(?:排除|不包含|不考虑|不含)\s*(?:[一二三四1234I]+/|早期|晚期)|(?:排除|不含)突变|(?:美国|欧洲|日本|德国|亚洲|韩国|英国|加拿大|境外|海外)(?!.*中国)|随机对照|单臂|双盲|安慰剂|干预组|入组人数|招募人数|仅中国|只有中国|单中心",
        q,
    ):
        raise Clarify("该地区、分期组合或试验设计暂不支持自动筛选，请缩小条件后重试。")
    if re.search(
        r"正在进行|活跃|招募结束|未招募|停止招募|不再招募|招募完成|未开始招募以外|已招募|招募中的?除外|招募已结束",
        q,
    ):
        raise Clarify("请明确登记状态，例如正在招募、已完成或已终止。")
    if re.search("招募|完成|终止|暂停|撤回", q) and re.search(
        "除外|以外|未完成|未终止", q
    ):
        raise Clarify("请使用排除加具体登记状态，如排除已终止。")
    statuses = list(old.get("statuses", []))
    omitted = list(old.get("exclude_statuses", []))
    if "全部状态" in q or "不限状态" in q or "所有状态" in q:
        statuses, omitted = [], []
    matches = list(re.finditer("|".join(sorted(STATUS, key=len, reverse=True)), q))
    if matches:
        statuses, omitted = [], []
        prev = 0
        out = False
        for m in matches:
            prefix = q[prev : m.start()]
            if re.search("(?:" + NEG + r")已?\s*$", prefix):
                out = True
            elif not re.fullmatch(r"[、和或与及已\s]*", prefix):
                out = False
            prev = m.end()
            (omitted if out else statuses).append(STATUS[m[0]])
        if set(statuses) & set(omitted):
            raise Clarify("登记状态的纳入与排除条件冲突，请重新指定。")
    elif "招募" in q or "进行中" in q:
        raise Clarify("请指定正在招募或尚未开始招募。")
    phases = list(old.get("phases", []))
    excluded = list(old.get("exclude_phases", []))
    exact = old.get("exact_phase", False)
    if re.search(r"(全部|所有|不限)(临床)?分?期|分期不限|^(全部|所有|不限)$", q):
        phases, excluded, exact = [], [], False
    if re.search("早中期|晚期研究|早期研究", q):
        raise Clarify("请区分疾病阶段与试验分期，指定具体试验分期后再检索。")
    if re.search("中后期", q):
        term = re.search("中后期|早中期|早期研究|晚期研究", original)[0]
        raise Clarify(
            "不同团队对临床阶段的定义可能不同，请确认纳入范围。",
            [
                (label, original.replace(term, repl))
                for label, repl in [
                    ("含 II 或 III 期", "含 II 期或 III 期"),
                    ("仅独立 III 期", "严格 III 期"),
                ]
            ],
        )
    if re.search(r"(?:I|II|III|IV|[1-4])\s*/\s*(?:I|II|III|IV|[1-4])\s*期", q):
        raise Clarify(
            "请区分混合分期与任一分期。可输入含 II 期或 III 期，或严格 II 期。"
        )
    if re.search(
        r"分期未标|未标注分期|早期\s*I|仅混合|不含未标注|只看早期|仅看早期|只看晚期", q
    ):
        raise Clarify("请指定 I 至 IV 期，早期 I 期随 I 期统计。")
    if re.search("期|PHASE", q):
        if re.search(r"(?<!I)V期|[五六七八九十5-9]期|[ⅠⅡⅢI123][AB]期", q):
            raise ValueError("未支持该临床分期。")
        tokens = list(PHASE.finditer(q))
        if tokens:
            phases, excluded = [], []
            exact = bool(re.search("严格|独立分期|不含混合|不含联合", q))
            negative = False
            prev = 0
            for m in tokens:
                prefix = q[prev : m.start()]
                if re.search("(?:" + NEG + r")\s*(?:PHASE\s*)?$", prefix):
                    negative = True
                elif re.search("仅|纳入|只看|包含|只要", prefix):
                    negative = False
                value = NUM.get(m[1], m[1])
                (excluded if negative else phases).append(value)
                prev = m.end()
            if re.search(
                "除外|以上|以下|及以后|及之前|期到|期至|期[-–]|(?<![0-9])[I1-4]-[I1-4](?![0-9])",
                q,
            ) or set(phases) & set(excluded):
                raise Clarify("分期条件有歧义，请列出要纳入或排除的各期。")
        elif re.search(r"排除|只看.*期|不考虑", q) and not matches:
            raise Clarify("请指定 I 至 IV 期中的具体分期。")
    if re.search(r"(?:排除|不含|不看|不包括|剔除|去掉|不考虑|不要)", q) and not (
        excluded or omitted or exact
    ):
        raise Clarify("无法确认排除条件，请明确要排除的分期或登记状态。")
    return dict(
        start=min(years),
        end=max(years),
        years=years,
        phases=phases,
        exclude_phases=excluded,
        exact_phase=exact,
        statuses=statuses,
        exclude_statuses=omitted,
    )


def parse_scope(text, prior):
    q = text.upper().replace("Ⅲ", "III").replace("Ⅱ", "II").replace("Ⅰ", "I")
    if re.search(r"排除|不包括|不含|不考虑|不看|剔除|去掉", q):
        if any(
            re.search(r"(?:排除|不包括|不含|不考虑|不看|剔除|去掉)\s*(?:" + v + ")", q)
            for v in PATTERNS.values()
        ):
            raise Clarify("暂不支持排除靶点，请直接列出要研究的靶点。")
    targets = [k for k, v in PATTERNS.items() if re.search(v, q)]
    targets.sort(key=lambda k: re.search(PATTERNS[k], q).start())
    remaining = q
    diseases = []
    for key, label in DISEASES.items():
        for alias in (
            label,
            key.upper(),
            "NON-SMALL CELL LUNG CANCER" if key == "NSCLC" else label,
        ):
            if alias in remaining:
                diseases.append(key)
                remaining = remaining.replace(alias, " ")
    if len(set(diseases)) > 1 or re.search(
        r"癌|白血病|肉瘤|淋巴瘤|小细胞肺|SCLC|CANCER|乳腺|结直肠", remaining
    ):
        raise ValueError(
            "请一次选择一个支持的疾病，例如非小细胞肺癌、乳腺癌或结直肠癌。"
        )
    disease = (
        diseases[0]
        if diseases
        else ("NSCLC" if targets else prior.get("disease", "NSCLC"))
    )
    for pattern in PATTERNS.values():
        remaining = re.sub(pattern, " ", remaining)
    unknown = set(re.findall(r"[A-Z][A-Z0-9.-]+", remaining)) - {
        "II",
        "III",
        "IV",
        "PHASE",
        "ADC",
        "TKI",
        "VS",
        "AND",
        "OR",
        "NCT",
        "FDA",
        "PMC",
        "BMS",
        "MIRATI",
        "BAYER",
        "AMGEN",
        "SEC",
        "EDGAR",
        "COMPANY",
        "COMPANYFACTS",
        "FACTS",
        "ADAGRASIB",
        "MRTX849",
        "KRAZATI",
    }
    if unknown and (targets or prior):
        raise ValueError("包含未识别的靶点或筛选条件，请检查研究范围。")
    if re.search(
        r"企业国籍|中国企业|国内企业|中国药企|国产|中国申办方|中国患者|中国入组|国内获批|中国获批|中国市场",
        q,
    ):
        raise ValueError(
            "研究地点无法证明企业归属、入组人数或上市情况，请改查中国中心参与。"
        )
    if re.search(
        r"疗效排名|用药建议|生存率|股价|天气|美国境内|专利|市场占有|临床获益|治疗推荐|处方|剂量|安全性|中位生存",
        q,
    ):
        raise ValueError("公开登记与题录无法支持该判断。请改查年度登记、分期或申办方。")
    if re.search(
        r"仅限|筛选|只看|仅看|排除|只要|仅纳入|限定|只纳入|只统计", q
    ) and re.search(r"美国|欧洲|亚洲|日韩|医院|公司", q):
        raise ValueError("暂不支持该地区或机构类型筛选，可导出登记明细继续核对。")
    if re.search(
        r"(?:不含|排除|不看)\s*(?:国内|中国|突变)|(?:除外|以外).*?状态",
        q,
    ):
        raise Clarify("暂不支持这样的排除条件，请指定要纳入的靶点或地区对照。")
    if re.search("市场|份额|价格|销售(?!里程碑)|未披露|独家权益预测", q):
        raise ValueError("公开披露不能支持市场规模、份额、定价或未披露条款。")
    if re.search("营收|收入", q) and not re.search(
        "集团|企业|再鼎|拜耳|AMGEN|BMS|公司", q
    ):
        raise ValueError("仅支持企业集团收入，不提供靶点收入。")
    deal = re.search(
        "授权|许可费|交易|商业|首付|里程碑|并购|收购|权益|MIRATI|ADAGRASIB|MRTX849|KRAZATI",
        q,
    )
    profile = re.search(
        "企业|收入|营收|财报|年报|管线核查|拜耳|安进|百时美施贵宝|EDGAR|COMPANY ?FACTS|研发费用|研发投入|再鼎|BAYER|BMS|AMGEN|SEC",
        q,
    )
    if (
        not targets
        and not prior
        and (deal or profile or re.search("趋势|对比|调研|登记|参与|试验", q))
    ):
        raise Clarify(
            "请选择研究靶点。补充后将沿用原问题中的年份和地区条件。",
            [
                (k, k + " " + text)
                for k in (("KRAS",) if deal else ("KRAS", "EGFR", "HER2"))
            ],
        )
    if not targets and (
        not prior
        or not deal
        and not profile
        and not re.search(
            r"中后期|严格|含 II|排除|不含|不限|暂停|撤回|招募|终止|完成|竞争|中国|国内|中外|境内|联网|实时|继续|只看|仅看|改成|改为|其中|上次|技术路线|对比|ADC|TKI|申办|竞争|分期|趋势|论文|文献|阶段|全部|所有|近.{1,2}年|20\d\d",
            q,
        )
    ):
        return None
    if not targets and re.search(r"[A-Z]{2,}\d+|BAY[- ]?\d+", q.replace("MRTX849", "")):
        raise ValueError("无法确认新靶点，请明确指定靶点。")
    old = {} if targets else prior
    target = targets[0] if targets else old["target"]
    filters = constraints(q, text, old)
    compared = targets[1:] if targets else old.get("compare", [])
    business = (
        "deal" if deal else old.get("business") or ("profile" if profile else None)
    )
    if business and (
        compared or disease != "NSCLC" or (business == "deal" and target != "KRAS")
    ):
        raise ValueError(
            "企业核查支持单靶点非小细胞肺癌。交易仅收录 KRAS 再鼎与 Mirati 的公开授权。"
        )
    if len(compared) > 2:
        raise ValueError("单次最多对比三个靶点。")
    if "离线" in q and any(
        source_for(t, disease, False) == "live" for t in [target, *compared]
    ):
        raise ValueError("该主题需要联网，离线仅支持非小细胞肺癌 HER2、EGFR、KRAS。")
    return dict(
        **({"business": business} if business else {}),
        target=target,
        disease=disease,
        china_detail=bool(re.search(r"(?:只看|仅看|仅|只列出)\s*(?:中国|国内)", q)),
        regional=bool(
            re.search("中国|国内|中外|境内|全球对比|海外|研究中心|国际多中心", q)
            or old.get("regional")
        ),
        live=bool(re.search("联网|实时|在线检索", q) or old.get("live"))
        and "离线" not in q,
        compare=compared,
        **filters,
        mutation=False
        if "全部突变状态" in q
        else ("突变" in q or old.get("mutation", False)),
    )
