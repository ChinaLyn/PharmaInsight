"""下载可复现的非患者隐私公开研究元数据：仅发布完整快照，确保检索结果稳定一致。"""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from src.config import DATA_DIR

TARGETS = {"HER2": "(HER2 OR ERBB2)", "EGFR": "EGFR", "KRAS": "KRAS"}
YEARS = range(2021, 2026)
FILE = DATA_DIR / "research" / "nsclc.json"
CT = "https://clinicaltrials.gov/api/v2/studies?"
PMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search?"


def fetch(url):
    for attempt in range(3):
        try:
            with urlopen(
                Request(
                    url,
                    headers={
                        "User-Agent": "PharmaInsight/1.0",
                        "Accept": "application/json",
                    },
                ),
                timeout=12,
            ) as response:
                return json.load(response)
        except (OSError, ValueError):
            if attempt == 2:
                raise
            time.sleep(2**attempt)


DISEASES = {
    "NSCLC": "非小细胞肺癌",
    "breast cancer": "乳腺癌",
    "colorectal cancer": "结直肠癌",
    "gastric cancer": "胃癌",
    "melanoma": "黑色素瘤",
    "lung cancer": "肺癌",
}


def site_fields(protocol):
    sites = protocol.get("contactsLocationsModule", {}).get("locations", [])
    return {
        "countries": sorted({x["country"] for x in sites if x.get("country")}),
        "china_cities": sorted(
            {x["city"] for x in sites if x.get("country") == "China" and x.get("city")}
        ),
        "incomplete": not sites or any(not x.get("country") for x in sites),
    }


def trials(target, disease="NSCLC", start=2021, end=2025):
    params = {
        "query.cond": disease,
        "query.term": TARGETS.get(target, target)
        + f" AND AREA[StudyType]INTERVENTIONAL AND AREA[StudyFirstPostDate]RANGE[{start}-01-01,{end}-12-31]",
        "pageSize": 500,
        "countTotal": "true",
        "fields": "NCTId,BriefTitle,LeadSponsorName,StudyFirstPostDate,Phase,OverallStatus,InterventionName,Condition,LocationCountry,LocationCity",
    }
    base = CT + urlencode(params)
    rows = {}
    tokens = set()
    while True:
        page = fetch(CT + urlencode(params))
        if not tokens:
            total = page["totalCount"]
            if total > 5000:
                raise ValueError("too many trials")
        for study in page["studies"]:
            p = study["protocolSection"]
            ident = p["identificationModule"]
            status = p["statusModule"]
            key = ident["nctId"]
            rows[key] = dict(
                nct=key,
                **site_fields(p),
                title=ident["briefTitle"],
                posted=status["studyFirstPostDateStruct"]["date"],
                status=status["overallStatus"],
                sponsor=p["sponsorCollaboratorsModule"]["leadSponsor"]["name"],
                phase="/".join(
                    v.replace("PHASE", "")
                    for v in p.get("designModule", {}).get("phases", [])
                )
                or "NA",
                conditions=p.get("conditionsModule", {}).get("conditions", []),
                interventions=[
                    x["name"]
                    for x in p.get("armsInterventionsModule", {}).get(
                        "interventions", []
                    )
                ],
            )
        if not page.get("nextPageToken"):
            break
        token = page["nextPageToken"]
        if token in tokens or len(tokens) >= 10:
            raise ValueError("invalid registry pagination")
        tokens.add(token)
        params["pageToken"] = token
    if len(rows) != total or not rows:
        raise ValueError(f"{target}: incomplete registry response")
    return dict(
        query=base,
        count=len(rows),
        trials=sorted(rows.values(), key=lambda r: r["posted"], reverse=True),
    )


def papers(pair, disease="NSCLC", supplemental=False):
    target, year = pair
    term = f'"{disease}"' if " " in disease else disease
    query = f"TITLE_ABS:{target} AND TITLE_ABS:{term} AND SRC:MED AND PUB_YEAR:{year}"
    if supplemental:
        query += " AND HAS_ABSTRACT:Y"
    url = PMC + urlencode(
        dict(query=query, format="json", pageSize=12, resultType="core")
    )
    page = fetch(url)
    items = [
        dict(
            pmid=r["pmid"],
            title=r["title"],
            journal=r.get("journalTitle")
            or (r.get("journalInfo") or {}).get("journal", {}).get("title", ""),
            abstract=r.get("abstractText") or "",
            year=year,
            doi=r.get("doi", ""),
        )
        for r in page["resultList"]["result"]
        if r.get("pmid") and r.get("title")
    ]
    if not items and page["hitCount"]:
        raise ValueError("No paper metadata")
    return target, year, dict(query=url, count=page["hitCount"], examples=items)


def live_topic(target, disease, start, end):
    """Build a per-request dataset. Never publish partial results to the snapshot."""
    topic = trials(target, disease, start, end)
    with ThreadPoolExecutor(3) as pool:
        futures = [
            pool.submit(papers, (target, y), disease) for y in range(start, end + 1)
        ]
        for job in futures:
            _, year, group = job.result()
            topic.setdefault("literature", {})[str(year)] = group
    topic["core"] = True
    return {
        "fetched": datetime.now(timezone.utc).isoformat(),
        "topics": {target: topic},
    }


def main():
    with ThreadPoolExecutor(3) as pool:
        data = dict(zip(TARGETS, pool.map(trials, TARGETS)))
        for t, y, group in pool.map(papers, [(t, y) for t in TARGETS for y in YEARS]):
            data[t].setdefault("literature", {})[str(y)] = group
    FILE.parent.mkdir(exist_ok=True)
    with NamedTemporaryFile("w", encoding="utf8", dir=FILE.parent, delete=False) as out:
        json.dump(
            dict(fetched=datetime.now(timezone.utc).isoformat(), topics=data),
            out,
            ensure_ascii=False,
        )
    Path(out.name).replace(FILE)
    print(FILE)


if __name__ == "__main__":
    main()
