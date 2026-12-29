"""医药命名实体识别（NER）与元数据增强：自动标准化中英文药名、化合物代号、适应症、靶器官与 NCT 编号。"""

from __future__ import annotations

import re
from typing import Dict, List

DRUG_SYNONYMS: Dict[str, List[str]] = {
    "Finerenone": ["finerenone", "kerendia", "bay 94-8862", "bay94-8862", "非奈利酮", "可申达"],
    "Darolutamide": ["darolutamide", "nubeqa", "bay 1841788", "odm-201", "达罗他胺", "诺倍戈"],
    "Sevabertinib": ["sevabertinib", "bay 2927088", "bay2927088", "塞伐替尼"],
    "Asundexian": ["asundexian", "bay 2433334", "bay2433334", "阿苏昔班"],
    "Aflibercept": ["aflibercept", "eylea", "eylea hd", "aflibercept 8mg", "aflibercept 8 mg", "阿柏西普", "艾力雅"],
    "Rivaroxaban": ["rivaroxaban", "xarelto", "利伐沙班", "拜瑞妥"],
    "Zongertinib": ["zongertinib", "bi 1810631"],
    "Trastuzumab deruxtecan": ["trastuzumab deruxtecan", "enhertu", "t-dxd", "德曲妥珠单抗"],
}

INDICATION_SYNONYMS: Dict[str, List[str]] = {
    "Chronic Kidney Disease": ["chronic kidney disease", "ckd", "dkd", "慢性肾脏病", "糖尿病肾病"],
    "Type 2 Diabetes": ["type 2 diabetes", "t2d", "2型糖尿病"],
    "Heart Failure": ["heart failure", "hfmref", "hfpef", "心衰", "心力衰竭"],
    "Prostate Cancer": ["prostate cancer", "mhspc", "nmcrpc", "前列腺癌"],
    "NSCLC": ["nsclc", "non-small cell lung cancer", "her2-mutant", "her2", "非小细胞肺癌", "肺癌"],
    "Atrial Fibrillation": ["atrial fibrillation", "afib", "房颤", "心房颤动"],
    "Secondary Stroke Prevention": ["stroke", "卒中", "脑卒中"],
    "nAMD": ["namd", "amd", "wet amd", "黄斑变性"],
    "DME": ["dme", "diabetic macular edema", "糖尿病黄斑水肿"],
}

ORGAN_SYNONYMS: Dict[str, List[str]] = {
    "Liver": ["liver", "hepatotoxicity", "hepatic", "alt", "ast", "transaminase", "肝毒", "肝酶", "肝脏"],
    "Kidney": ["kidney", "renal", "hyperkalemia", "potassium", "肾脏", "高钾血症", "血钾"],
    "CNS": ["cns", "brain", "bbb", "blood-brain barrier", "seizure", "中枢神经", "血脑屏障"],
    "GI Tract": ["diarrhea", "gastrointestinal", "腹泻", "胃肠道"],
    "Eye": ["ocular", "retinal", "intravitreal", "eye", "眼部", "视网膜"],
    "Hematology": ["bleeding", "hemorrhage", "aptt", "thrombosis", "出血", "凝血"],
}

PHASE_PATTERN = re.compile(r"\b(Phase\s*(?:I{1,3}|[1-3])(?:/(?:I{1,3}|[1-3]))?)\b", re.IGNORECASE)
NCT_PATTERN = re.compile(r"\b(NCT\d{8})\b", re.IGNORECASE)
COMPOUND_CODE_PATTERN = re.compile(r"\b((?:BAY|ODM|BI)[\s\-]?\d{2,8}(?:-\d{2,6})?)\b", re.IGNORECASE)


def extract_pharma_entities(text: str) -> Dict[str, List[str]]:
    """Extract normalized pharmaceutical entities from Chinese/English text."""
    lowered = text.lower()
    drugs: List[str] = []
    indications: List[str] = []
    organs: List[str] = []

    for canonical, aliases in DRUG_SYNONYMS.items():
        if any(alias in lowered for alias in aliases):
            drugs.append(canonical)

    for canonical, aliases in INDICATION_SYNONYMS.items():
        if any(alias in lowered for alias in aliases):
            indications.append(canonical)

    for canonical, aliases in ORGAN_SYNONYMS.items():
        if any(alias in lowered for alias in aliases):
            organs.append(canonical)

    phases = sorted({m.group(1).title() for m in PHASE_PATTERN.finditer(text)})
    nct_ids = sorted({m.group(1).upper() for m in NCT_PATTERN.finditer(text)})

    # Detect explicit compound codes mentioned in text that do NOT map to any known drug
    all_known_aliases = {a.replace(" ", "").replace("-", "") for aliases in DRUG_SYNONYMS.values() for a in aliases}
    unknown_compounds: List[str] = []
    for m in COMPOUND_CODE_PATTERN.finditer(text):
        raw_code = m.group(1).strip()
        norm_code = raw_code.lower().replace(" ", "").replace("-", "")
        if norm_code not in all_known_aliases:
            unknown_compounds.append(raw_code.upper())

    return {
        "drugs": drugs,
        "indications": indications,
        "organs": organs,
        "phases": phases,
        "nct_ids": nct_ids,
        "unknown_compounds": sorted(set(unknown_compounds)),
    }


def expand_query_terms(query: str, entities: Dict[str, List[str]]) -> List[str]:
    """Expand a user query with canonical English/Chinese synonyms for hybrid retrieval."""
    expanded: List[str] = [query]
    for drug in entities.get("drugs", []):
        aliases = DRUG_SYNONYMS.get(drug, [])
        expanded.append(f"{drug} " + " ".join(aliases[:3]))
    for ind in entities.get("indications", []):
        aliases = INDICATION_SYNONYMS.get(ind, [])
        expanded.append(f"{ind} " + " ".join(aliases[:2]))
    for organ in entities.get("organs", []):
        aliases = ORGAN_SYNONYMS.get(organ, [])
        expanded.append(f"{organ} " + " ".join(aliases[:2]))
    return expanded
