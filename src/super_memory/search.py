"""Lightweight keyword search over wiki pages (no third-party deps)."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Protocol

from .wiki import RELATED_HEADING, Page, WikiStore


def tokenize(text: str) -> list[str]:
    """ASCII words plus CJK bigrams, lowercased (lone CJK chars kept)."""
    text = text.lower()
    tokens = re.findall(r"[a-z0-9_][a-z0-9_\-\.]*", text)
    cjk = re.findall(r"[一-鿿]+", text)
    for run in cjk:
        if len(run) == 1:
            tokens.append(run)
        else:
            tokens.extend(run[i:i + 2] for i in range(len(run) - 1))
    return tokens


def weak_tokenize(text: str) -> list[str]:
    """Low-confidence tokens: CJK unigrams from multi-char runs, crude English stems."""
    text = text.lower()
    weak: list[str] = []
    for run in re.findall(r"[一-鿿]+", text):
        if len(run) > 1:
            weak.extend(run)
    for tok in re.findall(r"[a-z]+", text):
        if len(tok) > 4:
            for suf in ("ing", "ed", "es", "s"):
                if tok.endswith(suf) and len(tok) - len(suf) >= 3:
                    weak.append(tok[:-len(suf)])
                    break
    return [t for t in dict.fromkeys(weak) if t not in tokenize(text)]


@dataclass
class Hit:
    page: Page
    score: float
    snippet: str
    tokens: tuple[str, ...] = ()


def _snippet(page: Page, query_tokens: list[str], width: int = 200, *, headings: bool = False) -> str:
    for heading, body in page.sections.items():
        if headings and any(tok in heading.lower() for tok in query_tokens):
            return f"[{heading}] " + body[:width].replace("\n", " ")
        for line in body.splitlines():
            line = line.strip()
            if not line:
                continue
            low = line.lower()
            if any(tok in low for tok in query_tokens):
                return f"[{heading}] " + (line if len(line) <= width else line[:width] + "…")
    body = next(iter(page.sections.values()), "")
    return body[:width].replace("\n", " ")


def _score_page(page: Page, q_tokens: list[str], q_weak: list[str], *, headings: bool = False) -> float:
    score = 0.0
    slug_tokens = tokenize(page.slug)
    title_low = page.title.lower()
    summary_low = page.summary.lower()
    body_text = "\n".join(page.sections.values()).lower()
    if headings:
        body_text += "\n" + "\n".join(page.sections).lower()
    for tok in q_tokens:
        if tok in slug_tokens or tok in title_low:
            score += 5.0
        if tok in summary_low:
            score += 3.0
        score += min(body_text.count(tok), 10) * 1.0
    for tok in q_weak:
        score += min(body_text.count(tok), 10) * 0.5
    return score


class PageSource(Protocol):
    def list_pages(self) -> list[Page]: ...


def search(store: PageSource, query: str | list[str], limit: int = 5, *, headings: bool = True) -> list[Hit]:
    queries = [query] if isinstance(query, str) else list(query)
    pages = store.list_pages()
    if isinstance(store, WikiStore):
        # Personal Related sections are generated links, not searchable notes.
        pages = [replace(p, sections={k: v for k, v in p.sections.items() if k != RELATED_HEADING})
                 if RELATED_HEADING in p.sections else p for p in pages]
    best: dict[str, tuple[Page, float, list[str], tuple[str, ...]]] = {}
    for q in queries:
        q_tokens = tokenize(q)
        if not q_tokens:
            continue
        q_weak = weak_tokenize(q)
        # Prefer a complete query (especially a CJK phrase) before its individual tokens.
        terms = tuple(dict.fromkeys([q.strip().lower(), *q_tokens, *q_weak]))
        for page in pages:
            score = _score_page(page, q_tokens, q_weak, headings=headings)
            if score > 0:
                prev = best.get(page.slug)
                if prev is None or score > prev[1]:
                    best[page.slug] = (page, score, q_tokens, terms)
    hits = [Hit(page=p, score=s, snippet=_snippet(p, toks, headings=headings), tokens=terms)
            for p, s, toks, terms in best.values()]
    hits.sort(key=lambda h: h.score, reverse=True)
    return hits[:limit]


def _excerpt(text: str, tokens: tuple[str, ...], budget: int) -> str:
    """Keep the matching passage, even when the match is late in a long line."""
    if len(text) <= budget:
        return text
    heading = text.partition("\n")[0] + "\n"
    low = text.lower()
    for token in tokens:
        pos = low.find(token, len(heading))
        if pos < 0:
            pos = low.find(token)
        if pos >= 0:
            break
    else:
        return text[:budget]
    marker = "…"
    if pos < len(heading) or len(heading) + len(token) + 2 > budget:
        heading = ""
    if budget < len(token) + 2:
        return text[pos:pos + budget]
    width = budget - len(heading) - 2
    start = min(max(len(heading), pos - (width - len(token)) // 2), len(text) - width)
    end = start + width
    return (heading + (marker if start > len(heading) else "") + text[start:end]
            + (marker if end < len(text) else ""))


def build_injection(store: WikiStore, query: str | list[str], max_chars: int = 4000, limit: int = 5) -> str:
    """Render top hits as a memory block suitable for pasting into a new session."""
    return render_hits(search(store, query, limit=limit), max_chars)


def _page_text(hit: Hit, space: str = "") -> str:
    page = hit.page
    source = f"[{space}] " if space else ""
    personal = space in ("", "personal")
    path = "wiki" if personal else f"spaces/{space}"
    block = [f"## {source}{page.title} ({path}/pages/{page.slug}.md)"]
    if page.summary:
        block.append(page.summary)
    block.append("")
    for heading, body in page.sections.items():
        if not personal or heading != RELATED_HEADING:
            block.extend([f"### {heading}", body.strip(), ""])
    return "\n".join(block)


def render_hits(hits: list[Hit], max_chars: int) -> str:
    if not hits or max_chars <= 0:
        return ""
    header = "# Relevant memory (from super-memory wiki)\n\n"
    output = header if max_chars >= len(header) + 64 else ""
    for hit in hits:
        text = _page_text(hit)
        separator = "\n" if output and output != header else ""
        remaining = max_chars - len(output) - len(separator)
        if remaining <= 0:
            break
        output += separator + _excerpt(text, hit.tokens, remaining)
        if len(text) > remaining:
            break
    return output


def _split_budget(capacities: list[int], total: int) -> list[int]:
    """Split evenly, returning unused room from the smallest sources first."""
    budgets = [0] * len(capacities)
    for i, index in enumerate(sorted(range(len(capacities)), key=capacities.__getitem__)):
        room = min(capacities[index], total // (len(capacities) - i))
        budgets[index] = room
        total -= room
    return budgets


def render_spaces(groups: dict[str, list[Hit]], max_chars: int) -> str:
    """Reserve half for personal memory, then share the rest among matching teams."""
    blocks = {name: [(_page_text(h, name), h.tokens) for h in hits]
              for name, hits in groups.items() if hits}
    if not blocks or max_chars <= 0:
        return ""
    sizes = {name: sum(len(text) for text, _ in entries) + len(entries) - 1
             for name, entries in blocks.items()}
    personal = sizes.pop("personal", 0)
    total = max(0, max_chars - len(blocks) + 1)
    private, shared = _split_budget([personal, sum(sizes.values())], total)
    limits = dict(zip(sizes, _split_budget(list(sizes.values()), shared)))
    limits["personal"] = private
    parts = []
    for name, entries in blocks.items():
        remaining = limits[name]
        for text, tokens in entries:
            # Even when a title cannot fit, never inject an unattributed excerpt.
            label = f"[{name}] "
            if remaining <= len(label):
                break
            if len(text) > remaining:
                excerpt = _excerpt(text, tokens, remaining)
                if not excerpt.startswith("## " + label):
                    excerpt = label + _excerpt(text, tokens, remaining - len(label))
                parts.append(excerpt)
                break
            parts.append(text)
            remaining -= len(text) + 1
    return "\n".join(parts)
