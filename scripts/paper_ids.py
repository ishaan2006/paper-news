"""Strict paper identity and broad-field helpers for recognized public URLs."""
from __future__ import annotations

import re
from urllib.parse import unquote, urlsplit

_DOI = re.compile(r"10\.[0-9]{4,9}/[^\s\x00-\x20<>\"{}|\\^`]+\Z", re.I)
_ARXIV_DOI = re.compile(r"10\.48550/arxiv\.([0-9]{4}\.[0-9]{4,5})(?:v[1-9][0-9]*)?\Z", re.I)
_ARXIV_ID = re.compile(r"[0-9]{4}\.[0-9]{4,5}\Z")


def doi_key(raw_doi):
    """Return a normalized DOI key, accepting DOI text or an HTTPS doi.org URL."""
    if not isinstance(raw_doi, str):
        return None
    value = raw_doi.strip()
    if value.lower().startswith("https://doi.org/"):
        u = urlsplit(value)
        if u.scheme != "https" or u.netloc.lower() != "doi.org" or u.query or u.fragment:
            return None
        value = unquote(u.path.lstrip("/"))
    elif value.lower().startswith(("http://", "https://")):
        return None
    value = re.sub(r"^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)", "", value, flags=re.I)
    if not _DOI.fullmatch(value):
        return None
    value = value.lower()
    match = _ARXIV_DOI.fullmatch(value)
    if match and _ARXIV_ID.fullmatch(match.group(1)):
        return match.group(1)
    return "doi:" + value


_DOI_HOSTS = {"doi.org", "dx.doi.org", "biorxiv.org", "www.biorxiv.org",
              "medrxiv.org", "www.medrxiv.org", "nature.com", "www.nature.com",
              "science.org", "www.science.org", "pnas.org", "www.pnas.org",
              "cell.com", "www.cell.com", "journals.plos.org", "academic.oup.com",
              "link.springer.com", "onlinelibrary.wiley.com", "pubmed.ncbi.nlm.nih.gov"}


def paper_key(url):
    """Resolve only known DOI and arXiv URL forms; unknown URL shapes stay unresolved."""
    if not isinstance(url, str):
        return None
    try:
        u = urlsplit(url)
        host = (u.hostname or "").lower()
        if u.scheme.lower() != "https" or u.username or u.password or u.port or u.netloc.lower() != host:
            return None
        path = unquote(u.path)
    except (ValueError, UnicodeError):
        return None
    if u.query or u.fragment:
        return None
    if host in {"arxiv.org", "www.arxiv.org", "export.arxiv.org"}:
        m = re.fullmatch(r"/(?:abs|pdf|html)/([0-9]{4}\.[0-9]{4,5})(?:v[1-9][0-9]*)?(?:\.pdf)?/?", path)
        return m.group(1) if m else None
    if host not in _DOI_HOSTS:
        return None
    if host in {"doi.org", "dx.doi.org"}:
        return doi_key(path.lstrip("/"))
    # Only documented DOI-bearing article routes are accepted; opaque slugs remain unresolved.
    candidates = []
    for pattern in (r"/content/(10\.[0-9]{4,9}/.+)",
                    r"/doi/(?:full/|abs/|pdf/)?(10\.[0-9]{4,9}/.+)",
                    r"/article/(10\.[0-9]{4,9}/.+)", r"/(10\.[0-9]{4,9}/.+)"):
        m = re.fullmatch(pattern, path.rstrip("/"), re.I)
        if m:
            candidates.append(m.group(1))
    if len(set(candidates)) != 1: return None
    candidate = candidates[0]
    if host.endswith(("biorxiv.org", "medrxiv.org")):
        candidate = re.sub(r"(?:\.full)?\.pdf\Z", "", candidate, flags=re.I)
        candidate = re.sub(r"\.full\Z", "", candidate, flags=re.I)
        candidate = re.sub(r"v[1-9][0-9]*\Z", "", candidate, flags=re.I)
    return doi_key(candidate)


_FIELD_MAP = {
    "cs": "computing", "eess": "engineering", "math": "math-stat", "stat": "math-stat",
    "astro-ph": "physics", "cond-mat": "physics", "gr-qc": "physics", "hep-ex": "physics",
    "hep-lat": "physics", "hep-ph": "physics", "hep-th": "physics", "math-ph": "physics",
    "nlin": "physics", "nucl-ex": "physics", "nucl-th": "physics", "physics": "physics",
    "quant-ph": "physics",
    "q-bio": "biology", "bio": "biology", "biology": "biology", "neuroscience": "biology",
    "med": "medicine", "medicine": "medicine", "clinical-medicine": "medicine",
    "econ": "economics", "q-fin": "economics", "economics": "economics",
    "bioinformatics": "biology", "genetics": "biology", "genomics": "biology",
    "neurosciences": "biology", "immunology": "biology", "microbiology": "biology",
    "cell-biology": "biology", "molecular-biology": "biology", "ecology": "biology",
    "animal-behavior-and-cognition": "biology", "biochemistry": "biology",
    "biophysics": "biology", "cancer-biology": "biology", "clinical-trials": "biology",
    "developmental-biology": "biology", "evolutionary-biology": "biology",
    "paleontology": "biology", "pharmacology-and-toxicology": "biology",
    "physiology": "biology", "plant-biology": "biology",
    "scientific-communication-and-education": "biology", "synthetic-biology": "biology",
    "systems-biology": "biology", "zoology": "biology",
    "infectious-diseases": "medicine", "epidemiology": "medicine", "public-health": "medicine",
    "health-informatics": "medicine", "oncology": "medicine", "psychiatry": "medicine",
    "nursing": "medicine", "surgery": "medicine", "pathology": "medicine",
    "addiction-medicine": "medicine", "allergy-and-immunology": "medicine",
    "anesthesia": "medicine", "cardiovascular-medicine": "medicine",
    "dentistry-and-oral-medicine": "medicine", "dermatology": "medicine",
    "emergency-medicine": "medicine", "endocrinology": "medicine",
    "endocrinology-and-metabolism": "medicine", "forensic-medicine": "medicine",
    "gastroenterology": "medicine", "genetic-and-genomic-medicine": "medicine",
    "geriatric-medicine": "medicine", "health-policy": "medicine",
    "health-systems-and-quality-improvement": "medicine", "hematology": "medicine",
    "hiv-aids": "medicine", "hiv/aids": "medicine",
    "intensive-care-and-critical-care-medicine": "medicine",
    "medical-education": "medicine", "medical-ethics": "medicine",
    "nephrology": "medicine", "neurology": "medicine", "nutrition": "medicine",
    "obstetrics-and-gynecology": "medicine",
    "occupational-and-environmental-health": "medicine", "ophthalmology": "medicine",
    "orthopedics": "medicine", "otolaryngology": "medicine",
    "palliative-medicine": "medicine", "pediatrics": "medicine",
    "pharmacology-and-therapeutics": "medicine", "primary-care-research": "medicine",
    "psychiatry-and-clinical-psychology": "medicine",
    "public-and-global-health": "medicine", "radiology-and-imaging": "medicine",
    "public-health-environmental-and-occupational-health": "medicine",
    "rehabilitation-medicine-and-physical-therapy": "medicine",
    "respiratory-medicine": "medicine", "rheumatology": "medicine",
    "sexual-and-reproductive-health": "medicine", "sports-medicine": "medicine",
    "toxicology": "medicine", "transplantation": "medicine", "urology": "medicine",
    "engineering": "engineering", "bioengineering": "engineering",
    "electrical-engineering": "engineering",
    "health-economics": "economics", "finance": "economics",
    "computer-science": "computing", "artificial-intelligence": "computing",
    "software": "computing", "information-systems": "computing",
    "mathematics": "math-stat", "applied-mathematics": "math-stat",
    "statistics": "math-stat", "statistics-and-probability": "math-stat",
    "physics-and-astronomy": "physics", "astronomy-and-astrophysics": "physics",
    "condensed-matter-physics": "physics", "nuclear-and-high-energy-physics": "physics",
    "general-medicine": "medicine", "immunology-and-microbiology": "medicine",
    "agricultural-and-biological-sciences": "biology",
    "biochemistry-genetics-and-molecular-biology": "biology",
    "economics-econometrics-and-finance": "economics",
    "economics-and-econometrics": "economics",
    "electrical-and-electronic-engineering": "engineering",
    "mechanical-engineering": "engineering", "biomedical-engineering": "engineering",
}


def paper_fields(subjects):
    """Map source subjects/categories to sorted broad filter slugs."""
    fields = set()
    for subject in subjects if isinstance(subjects, (list, tuple, set)) else ():
        if not isinstance(subject, str):
            continue
        value = subject.strip().lower()
        if ":" in value:
            prefix, value = value.split(":", 1)
            if prefix not in {"arxiv", "biorxiv", "medrxiv", "crossref", "europepmc"}:
                continue
        value = value.replace("&", " and ")
        value = re.sub(r"[\s_,]+", "-", value).strip("-")
        field = _FIELD_MAP.get(value.split(".", 1)[0])
        if field:
            fields.add(field)
    return sorted(fields)
