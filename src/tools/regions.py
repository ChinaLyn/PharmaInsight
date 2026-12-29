"""临床试验研究中心地区统计工具：按试验登记级别归类中国/联合/海外参与情况，国家标签严格遵循原始登记表。"""
from collections import Counter

GROUPS = ("china_only", "joint", "outside", "unknown", "partial_china")


def classify(row):
    countries = set(row.get("countries", ()))
    if "China" in countries:
        if len(countries) > 1:
            return "joint"
        return "partial_china" if row.get("incomplete") else "china_only"
    return "unknown" if not countries or row.get("incomplete") else "outside"


def china(row):
    return "China" in row.get("countries", ())


def summarize(rows, years):
    def counts(sample):
        parts = Counter(classify(row) for row in sample)
        cn = sum(china(row) for row in sample)
        return dict(total=len(sample), china=cn,
                    share_pct=round(100 * cn / len(sample), 1) if sample else None,
                    **{k: parts[k] for k in GROUPS})

    participating = [row for row in rows if china(row)]
    cities = Counter(city for row in participating for city in set(row["china_cities"]))
    sponsors = Counter(row["sponsor"] for row in participating)
    phases = Counter(row["phase"] for row in participating)
    return dict(**counts(rows),
                annual=[dict(year=y, **counts([t for t in rows if int(t["posted"][:4]) == y]))
                        for y in years],
                cities=cities.most_common(), sponsors=sponsors.most_common(),
                phases=dict(phases))


def validate(report):
    data = report["regions"]
    rows = report["trials"]
    return (
        sum(data[k] for k in GROUPS) == len(rows)
        and data["china"] == sum(china(t) for t in rows)
        == sum(data[k] for k in ("china_only", "joint", "partial_china"))
        == sum(d["china"] for d in data["annual"])
        and all(d["total"] == a["trials"] and d["year"] == a["year"]
                for d, a in zip(data["annual"], report["annual"]))
    )
