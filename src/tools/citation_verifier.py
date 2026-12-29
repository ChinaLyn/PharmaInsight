"""句级引用核验工具（词法与数值核对）：逐条校验每句声明中的数字和关键词是否都能在所引用的来源中找到依据。"""
import json
import re
from decimal import Decimal

from src.models import CitationCheck

CITATION_TAG_RE = re.compile(r"\[((?:DOC-[A-Z]+-\d+)|(?:SQL-\d+))\]")
NUMBER = re.compile(r"(?<![A-Za-z0-9])(-?\d+(?:\.\d+)?)(%?)")
TERM = re.compile(r"[a-zA-Z]{3,}|[\u4e00-\u9fff]{2,}")


def numbers(text):
    return {(Decimal(value), unit) for value, unit in NUMBER.findall(CITATION_TAG_RE.sub('', text))}


def statements(answer):
    for line in answer.splitlines():
        if not line.strip() or line.lstrip().startswith('#') or line.rstrip().endswith(('：', ':')):
            continue
        # Keep trailing citation tags with the statement they reference.
        line = re.sub(r'([。！？.!?])\s*((?:\[(?:SQL|DOC)-[A-Z0-9-]+\]\s*)+)', r'\2\1', line)
        for sentence in re.split(r'(?<=[。！？])|(?<=[!?])\s+|(?<!Inc\.)(?<!Ltd\.)(?<!Co\.)(?<!Corp\.)(?<=\.)\s+', line):
            if sentence.strip(' -*。'):
                yield sentence.strip()


def coverage(answer):
    parts = list(statements(answer))
    return sum(bool(CITATION_TAG_RE.search(p)) for p in parts) / max(1, len(parts))


def verify_citations(answer, chunks, sql_results):
    sources = {c.doc_id: (c.title, f"{c.title} {c.year} {c.content}") for c in chunks}
    for result in sql_results:
        if result.rows:
            sources[result.sql_id] = (result.description, json.dumps(result.rows, ensure_ascii=False))
    checks = []
    for sent in statements(answer):
        tags = CITATION_TAG_RE.findall(sent)
        if not tags:
            continue
        values = numbers(sent)
        terms = set(TERM.findall(CITATION_TAG_RE.sub('', sent).lower()))
        all_values = set()
        matches = []
        for tag in tags:
            title, source = sources.get(tag, ('UNKNOWN_SOURCE', ''))
            # SQL percentage columns store percentage points as plain numbers.
            if tag.startswith('SQL-'):
                source += ' ' + ' '.join(v+'%' for v in re.findall(r'_pct": (\d+(?:\.\d+)?)', source))
            supported = numbers(source)
            all_values.update(supported)
            overlap = terms.intersection(TERM.findall(source.lower()))
            matches.append((tag, title, source, bool(values & supported or overlap)))
        missing = values - all_values
        for tag, title, source, match in matches:
            ok = match and not missing
            reason = ('数值未匹配：' + ', '.join(f'{n}{u}' for n,u in sorted(missing)) if missing else
                      '来源存在且有词项或数字重合，语义需复核' if ok else '来源缺失或无词项及数字重合')
            checks.append(CitationCheck(tag, sent[:240], ok, title, source[:180], reason))
    return checks, round(sum(c.grounded for c in checks)/max(1, len(checks)), 4)
