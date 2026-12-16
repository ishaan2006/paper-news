"""Strict paper identity and broad-field helpers for recognized public URLs."""
from __future__ import annotations

import html
import re
from urllib.parse import parse_qsl, unquote, urlsplit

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
    try:
        query = [(k.lower(), v) for k, v in parse_qsl(u.query, keep_blank_values=True, max_num_fields=24)
                 if not k.lower().startswith('utm_') and k.lower() not in ('fbclid', 'gclid')]
    except ValueError:
        return None
    if host in {"ssrn.com", "www.ssrn.com", "papers.ssrn.com"}:
        routes = {"/abstract": "abstract", "/sol3/papers.cfm": "abstract_id",
                  "/sol3/delivery.cfm": "abstractid"}
        if len(query) == 1 and query[0][0] == routes.get(path.lower().rstrip("/")):
            number = query[0][1]
        elif not query and (m := re.fullmatch(r"/abstract=([0-9]+)/?", path, re.I)):
            number = m[1]
        else:
            return None
        return "doi:10.2139/ssrn." + number if re.fullmatch(r"[1-9][0-9]{0,11}", number) else None
    if host == "journals.plos.org" and re.fullmatch(r"/[a-z]+/article", path):
        if len(query) == 1 and query[0][0] == "id" and query[0][1].startswith("10.1371/"):
            return doi_key(query[0][1])
    if query:
        return None
    if host in {"nature.com", "www.nature.com"}:
        match = re.fullmatch(r"/articles/(s[0-9]{5}-[0-9]{3}-[0-9]{5}-[a-z0-9]|nature[0-9]+)(?:\.pdf)?/?", path, re.I)
        if match:
            return doi_key("10.1038/" + match[1])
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
    "biorxiv": "biology", "medrxiv": "medicine",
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
    "psychology": "medicine", "clinical-psychology": "medicine", "health-psychology": "medicine",
    "counseling-psychology": "medicine", "school-psychology": "medicine",
    "community-psychology": "medicine", "mental-health": "medicine", "psychopathology": "medicine",
    "psychotherapy": "medicine", "applied-psychology": "medicine",
    "developmental-and-educational-psychology": "medicine", "educational-psychology": "medicine",
    "cognitive-psychology": "biology", "experimental-and-cognitive-psychology": "biology",
    "experimental-psychology": "biology", "biological-psychology": "biology",
    "biopsychology": "biology", "neuropsychology": "biology",
    "neuropsychology-and-physiological-psychology": "biology", "behavioral-neuroscience": "biology",
    "cognitive-neuroscience": "biology", "cognitive-science": "biology",
    "cognition-and-perception": "biology", "neuroscience-and-neurobiology": "biology",
    "experimental-analysis-of-behavior": "biology", "applied-behavior-analysis": "biology",
    "developmental-psychology": "biology", "child-psychology": "biology",
    "psycholinguistics-and-neurolinguistics": "biology",
    "quantitative-psychology": "math-stat", "mathematical-psychology": "math-stat",
    "psychometrics": "math-stat", "computational-psychology": "computing",
    "human-computer-interaction": "computing", "human-factors-and-ergonomics": "engineering",
    "industrial-and-organizational-psychology": "economics", "social-psychology": "economics",
    "behavioral-economics": "economics", "decision-sciences": "economics",
    "judgment-and-decision-making": "economics",
    "educational-technology": "computing", "computer-science-education": "computing",
    "computing-education": "computing", "mathematics-education": "math-stat",
    "statistics-education": "math-stat", "science-and-mathematics-education": "math-stat",
    "educational-assessment-evaluation-and-research": "math-stat",
    "engineering-education": "engineering", "biology-education": "biology",
    "science-education": "biology", "physics-education": "physics",
    "economics-of-education": "economics",
    "earth-and-planetary-sciences": "physics", "earth-sciences": "physics",
    "earth-science": "physics", "geology": "physics", "geophysics": "physics",
    "geochemistry": "physics", "geochemistry-and-petrology": "physics",
    "atmospheric-science": "physics", "atmospheric-sciences": "physics",
    "climatology": "physics", "climate-science": "physics", "meteorology": "physics",
    "oceanography": "physics", "hydrology": "physics", "space-and-planetary-science": "physics",
    "planetary-science": "physics", "glaciology": "physics", "seismology": "physics",
    "global-and-planetary-change": "physics",
    "environmental-science": "biology", "environmental-sciences": "biology",
    "marine-biology": "biology", "ecology-and-evolutionary-biology": "biology",
    "environmental-engineering": "engineering", "civil-and-structural-engineering": "engineering",
    "water-science-and-technology": "engineering",
    "geotechnical-engineering-and-engineering-geology": "engineering",
    "cell": "biology", "molecular-cell-biology": "biology", "structural-biology": "biology",
    "computational-biology": "biology", "life-sciences": "biology",
    "biomedical-sciences": "biology", "biotechnology": "biology",
    "applied-microbiology-and-biotechnology": "biology", "virology": "biology",
    "botany": "biology", "plant-science": "biology", "animal-science-and-zoology": "biology",
    "aquatic-science": "biology", "stem-cell-research": "biology", "aging": "biology",
    "n-engl-j-med": "medicine", "new-england-journal-of-medicine": "medicine",
    "the-new-england-journal-of-medicine": "medicine", "lancet": "medicine",
    "the-lancet": "medicine", "jama": "medicine", "bmj": "medicine",
    "plos-med": "medicine", "plos-medicine": "medicine",
    "plos-biol": "biology", "plos-biology": "biology", "plos-comput-biol": "biology",
    "nat-med": "medicine", "nature-medicine": "medicine",
    "nat-biotechnol": "biology", "nature-biotechnology": "biology",
    "nat-genet": "biology", "nature-genetics": "biology",
    "nat-neurosci": "biology", "nature-neuroscience": "biology",
    "nat-methods": "biology", "nature-methods": "biology",
    "sci-transl-med": "medicine", "science-translational-medicine": "medicine",
    "biomedicine": "medicine", "biomedical-research": "medicine",
    "translational-medicine": "medicine", "internal-medicine": "medicine",
    "pharmacology": "medicine", "pharmacology-toxicology-and-pharmaceutics": "medicine",
    "pharmaceutical-science": "medicine", "health-sciences": "medicine",
    "health-professions": "medicine", "dentistry": "medicine", "veterinary": "medicine",
    "veterinary-medicine": "medicine", "cardiology": "medicine",
    "cardiology-and-cardiovascular-medicine": "medicine",
    "pulmonary-and-respiratory-medicine": "medicine",
    "critical-care-and-intensive-care-medicine": "medicine",
    "radiology-nuclear-medicine-and-imaging": "medicine",
    "clinical-neurology": "medicine", "global-health": "medicine",
    "immunotherapy": "medicine", "cancer-research": "medicine",
    "chemical-engineering": "engineering", "materials-science": "engineering",
    "energy": "engineering", "business-management-and-accounting": "economics",
    "econometrics": "economics", "public-economics": "economics",
    "macroeconomics": "economics", "microeconomics": "economics",
    "labor-economics": "economics", "computer-networks-and-communications": "computing",
    "machine-learning": "computing", "computer-vision-and-pattern-recognition": "computing",
    "computation-and-language": "computing", "natural-language-processing": "computing",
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
            if prefix not in {"arxiv", "biorxiv", "medrxiv", "crossref", "europepmc", "osf", "pubmed"}:
                continue
        value = value.replace("&", " and ")
        value = re.sub(r"[\s_,]+", "-", value).strip("-")
        field = _FIELD_MAP.get(value.split(".", 1)[0])
        if field:
            fields.add(field)
    return sorted(fields)


_ABSTRACT_HEADING_TAG = re.compile(
    r"<(?:[A-Za-z0-9_-]+:)?(?:title|h[1-6])(?:\s+[^>]*)?>\s*abstract\s*:?\s*</(?:[A-Za-z0-9_-]+:)?(?:title|h[1-6])>",
    re.I,
)
_HTML_TAG = re.compile(r"<[^\s<>][^>]*>")
_ARXIV_RSS_PREFIX = re.compile(r"^arXiv:\S+\s+Announce\s+Type:\s+\S+\s+Abstract:\s*", re.I)
_ABSTRACT_PREFIX = re.compile(r"^Abstract:\s*", re.I)
_SENTENCE_END = re.compile(r'([.!?])(["\'\)\]]*)(?=\s|$)')
_ABBREV = frozenset({
    "e.g", "i.e", "et al", "fig", "figs", "eq", "eqs", "vs",
    "dr", "prof", "mr", "mrs", "ms", "jr", "sr", "rev",
    "no", "vol", "pp", "ch", "sec", "ref", "refs", "approx",
})


def _is_sentence_break(text, start, punct):
    if punct != ".":
        return True
    before = text[:start]
    if before.endswith("."):
        return False
    if re.search(r"(?:^|\s)et\s+al\Z", before, re.I):
        return False
    if re.search(r"(?:^|[\s(\[\"'])(?:[A-Za-z]\.)+[A-Za-z]\Z", before):
        return False
    if re.search(r"(?:^|[\s(\[\"'.,])[A-Z]\Z", before):
        return False
    match = re.search(r"([A-Za-z]+)\Z", before)
    if match and match.group(1).lower() in _ABBREV:
        return False
    return True


def abstract_snippet(raw, max_sentences=2, max_chars=280):
    """Return a clean plain-text snippet of up to max_sentences and max_chars, or None."""
    if not isinstance(raw, str) or max_sentences < 1 or max_chars < 1:
        return None
    limit = min(int(max_chars), 400)
    text = html.unescape(raw)
    text = _ABSTRACT_HEADING_TAG.sub(" ", text)
    text = _HTML_TAG.sub(" ", text)
    text = " ".join(text.split())
    text = _ARXIV_RSS_PREFIX.sub("", text)
    text = _ABSTRACT_PREFIX.sub("", text)
    text = " ".join(text.split())
    if not text:
        return None

    count = 0
    snippet = text
    for match in _SENTENCE_END.finditer(text):
        if not _is_sentence_break(text, match.start(), match.group(1)):
            continue
        count += 1
        if count >= max_sentences:
            snippet = text[:match.end()].strip()
            break

    if len(snippet) <= limit:
        return snippet
    if limit == 1:
        return "…"
    prefix = snippet[:limit - 1]
    if not snippet[limit - 1].isspace():
        cut = prefix.rfind(" ")
        if cut > 0:
            prefix = prefix[:cut]
    prefix = prefix.rstrip(" ,;:")
    if not prefix:
        prefix = snippet[:limit - 1].rstrip()
    return (prefix + "…") if prefix else "…"
