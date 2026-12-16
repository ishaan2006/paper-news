"""Read simple, paper-local arXiv definitions as data. Never compile or unpack files to disk."""
import io
import logging
import re
import tarfile
import zlib

from scripts.arxiv import identity

COMMAND = re.compile(r"\\([A-Za-z]+)(?:\{\})?")
NAME = re.compile(r"[A-Za-z]{1,40}")
VALUE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 .,+:/-]{0,79}|\\(?:mathbb|mathcal|mathsf|mathrm|mathbf|mathfrak|operatorname)\{[A-Za-z0-9 ]{1,40}\}")
DEFINITION = re.compile(
    r"^[ \t]*\\(?:(?:newcommand|providecommand)\*?\s*(?:\{\\([A-Za-z]+)\}|\\([A-Za-z]+))|def\s*\\([A-Za-z]+))"
    r"\s*\{((?:[^{}\n]|\{[^{}\n]*\})*)\}", re.M)
# Short uppercase symbols, mixed-case names and explicit empty arguments are common custom commands.
CANDIDATE = re.compile(r"\\(?:[A-Z]{1,4}|[a-zA-Z]+[A-Z][a-zA-Z]*|[a-zA-Z]+(?=\{\})|tr|[a-z]+name)(?![A-Za-z])")
MAX_SOURCE = 8 << 20


def source_texts(data):
    if len(data) > MAX_SOURCE:
        raise ValueError("large source")
    if data.startswith(b'\x1f\x8b'):
        decoder = zlib.decompressobj(31)
        data = decoder.decompress(data, 24 << 20)
        if not decoder.eof:
            raise ValueError("oversized or incomplete source")
    if data.lstrip().startswith((b'%', b'\\')):
        yield data.decode('utf-8', 'replace')
        return
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:') as archive:
        for i, entry in enumerate(archive):
            if i >= 500:
                break
            if entry.isfile() and entry.sparse is None and entry.size <= 1 << 20 and entry.name.endswith(('.tex', '.sty')):
                yield archive.extractfile(entry).read().decode('utf-8', 'replace')


def definitions(data, wanted):
    values = {}
    for text in source_texts(data):
        for match in DEFINITION.finditer(text.split(r'\begin{document}', 1)[0]):
            braced, bare, defined, value = match.groups()
            name = braced or bare or defined
            if name in wanted and NAME.fullmatch(name):
                value = ' '.join(value.split())
                if values.setdefault(name, value) != value:
                    values[name] = ''
    return {k: v for k, v in values.items() if VALUE.fullmatch(v) and k != v}


def enrich(papers, previous, get):
    remaining = 5
    for key, paper in papers.items():
        version = paper.get('version')
        if paper.get('source') != 'arxiv' or type(version) is not int or version <= 0:
            continue
        fields = [(paper, 'title', 1000), (paper, 'abstract', 400), (paper.get('s2') or {}, 'tldr', 600)]
        prior = previous.get(key, {})
        macros = prior.get('tex_macros') if prior.get('version') == version else None
        if macros is None:
            if not remaining:
                continue
            text = " ".join(obj.get(field) or "" for obj, field, _ in fields)
            if not CANDIDATE.search(text):
                continue
            remaining -= 1
            try:
                identifier, _ = identity(key)
                status, _, body = get(f'https://arxiv.org/src/{identifier}v{version}')
                if status != 200:
                    continue
                macros = definitions(body, set(COMMAND.findall(text)))
            except (OSError, ValueError, EOFError, tarfile.TarError, zlib.error, OverflowError, RecursionError) as exc:
                logging.getLogger(__name__).warning("Skipping arXiv source %s: %s", key, exc)
                continue
        paper['tex_macros'] = macros
        for obj, field, limit in fields:
            if macros and obj.get(field):
                expanded = COMMAND.sub(lambda m: macros.get(m[1], m[0]), obj[field])
                if len(expanded) <= limit:
                    obj[field] = expanded
