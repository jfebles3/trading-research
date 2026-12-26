"""Bounded public source discovery for the local MNQ Scout inbox.

Network results are treated as untrusted text. A proposal is emitted only when
the source states an explicit close threshold, fixed stop, and fixed target.
"""
from __future__ import annotations

import base64
from html.parser import HTMLParser
import json
import math
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET


MAX_BYTES = 1_000_000
TIMEOUT = 8
SOURCES = (
    ("reddit", "https://www.reddit.com/search.rss?q=MNQ%20futures%20strategy&sort=new", "rss"),
    ("github", "https://api.github.com/search/repositories?q=MNQ+trading+strategy&sort=updated&per_page=10", "github"),
    ("arxiv", "https://export.arxiv.org/api/query?search_query=all%3AMNQ+OR+all%3A%22Nasdaq+futures%22+OR+all%3A%22index+futures%22&sortBy=submittedDate&start=0&max_results=10", "rss"),
    ("tradingview", "https://www.tradingview.com/scripts/search/mnq%20strategy/", "html"),
)
ALLOWED_HOSTS = {urllib.parse.urlsplit(endpoint).hostname for _, endpoint, _ in SOURCES}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        if data.strip():
            self.parts.append(data.strip())


def _plain(value):
    parser = _Text()
    parser.feed(value or "")
    return re.sub(r"\s+", " ", " ".join(parser.parts)).strip()


def _get(url):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
        raise ValueError("source host is not allowlisted")
    request = urllib.request.Request(url, headers={"User-Agent": "MNQ-Scout/1.0 (public research discovery)"})
    opener = urllib.request.build_opener(_NoRedirect)
    with opener.open(request, timeout=TIMEOUT) as response:
        content = response.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise ValueError("response exceeded size limit")
    return content


def _rss_items(raw):
    root = ET.fromstring(raw)
    items = root.findall(".//item")
    if not items:  # Atom feeds
        ns = {"a": "http://www.w3.org/2005/Atom"}
        for entry in root.findall(".//a:entry", ns):
            link = entry.find("a:link", ns)
            title = entry.findtext("a:title", "", ns)
            summary = entry.findtext("a:summary", "", ns) or entry.findtext("a:content", "", ns)
            yield (title, link.get("href", "") if link is not None else "", summary)
        return
    for item in items:
        yield (item.findtext("title", ""), item.findtext("link", ""), item.findtext("description", ""))


def _source_text(title, description):
    return (title + ". " + _plain(description))[:MAX_BYTES]


def _feed_candidates(kind, raw):
    if kind == "rss":
        for title, url, summary in _rss_items(raw):
            if url.startswith(("http://", "https://")):
                yield title.strip(), url, _source_text(title, summary)
    elif kind in ("github", "json"):
        data = json.loads(raw)
        hits = data.get("items", []) if kind == "github" else data.get("hits", [])
        for hit in hits:
            title = hit.get("full_name") or hit.get("title") or hit.get("story_title") or ""
            url = hit.get("html_url") or hit.get("url") or hit.get("story_url") or ""
            body = hit.get("description") or hit.get("story_text") or ""
            if kind == "github" and re.fullmatch(r"[\w.-]+/[\w.-]+", title) and url == "https://github.com/" + title:
                # Fetch documentation only. Never clone repositories or import public code.
                try:
                    readme = json.loads(_get("https://api.github.com/repos/" + title + "/readme"))
                    if readme.get("encoding") == "base64":
                        body += "\n" + base64.b64decode(readme["content"]).decode("utf-8", "replace")[:24000]
                except (OSError, ValueError, KeyError, TypeError):
                    pass  # The repository description is still usable.
            if title and url.startswith(("http://", "https://")):
                yield title.strip(), url, _source_text(title, body)
    elif kind == "html":
        markup = raw.decode("utf-8", "replace")
        for match in re.finditer(r'<a\b[^>]*href="(?P<path>/script/[^"?#]+)"[^>]*>(?P<body>.*?)</a>', markup, re.I | re.S):
            title = _plain(match.group("body"))
            if title:
                yield title, urllib.parse.urljoin("https://www.tradingview.com", match.group("path")), title


def _number_rule(text):
    """Parse only literal numeric price or range conditions with timeframe."""
    breakout = re.search(
        r"\b(1|2|3|5|10|15|30|60)[ -]?(?:minute|min|m)\s+(?:candle\s+|bar\s+)?clos(?:e|es)\s+"
        r"(above|below)\s+(?:the\s+)?(previous day(?:'s)?|yesterday's|15[ -]minute opening range)\s+(high|low)\b",
        text, re.I)
    if breakout:
        mins, direction, reference, edge = breakout.groups()
        reference = "opening15" if reference.startswith("15") else "previous"
        return dict(field=f"close_vs_{reference}_{edge.lower()}", operator="gt" if direction.lower() == "above" else "lt",
                    value=0, unit="ticks", timeframe=mins + "m")
    range_match = re.search(
        r"\b(?P<mins>1|2|3|5|10|15|30|60|240)[ -]?minute\s+range\s+(?:exceeds|above|over|greater than|at least)\s+(?P<num>\d+(?:\.\d+)?)\s+points?\b",
        text, re.I,
    )
    if range_match:
        word = re.search(r"\b(exceeds|above|over|greater than|at least)\b", range_match.group(0), re.I).group(1).lower()
        return {"field": "range", "operator": "gte" if word == "at least" else "gt",
                "value": float(range_match.group("num")), "unit": "points",
                "timeframe": range_match.group("mins") + "m"}
    field_names = "close|price"
    match = re.search(
        rf"\b(?P<field>{field_names})\s+(?P<op>above|over|greater than|at least|below|under|less than|at most)\s+(?P<num>\d+(?:\.\d+)?)\s*(?P<unit>points?|ticks?)?\s+(?:on|for|of)\s+(?P<mins>1|2|3|5|10|15|30|60|240)[ -]?minute\b",
        text, re.I,
    )
    if not match:
        return None
    op_word, unit_word = match.group("op").lower(), (match.group("unit") or "price").lower()
    operators = {"above": "gt", "over": "gt", "greater than": "gt", "at least": "gte",
                 "below": "lt", "under": "lt", "less than": "lt", "at most": "lte"}
    return {"field": "close", "operator": operators[op_word], "value": float(match.group("num")),
            "unit": "points" if unit_word.startswith("point") else "ticks" if unit_word.startswith("tick") else "price",
            "timeframe": match.group("mins") + "m"}


def _distance(text, kind):
    if kind == "stop":
        pattern = r"\b(?:stop(?:[- ]loss)?|risk)\s*(?:of|at|=|:)?\s*(\d+(?:\.\d+)?)\s*(ticks?|points?)\b"
    else:
        pattern = r"\b(?:take[- ]profit|target|profit target)\s*(?:of|at|=|:)?\s*(\d+(?:\.\d+)?)\s*(ticks?|points?)\b"
    match = re.search(pattern, text, re.I)
    if not match:
        return None
    unit = "ticks" if match.group(2).lower().startswith("tick") else "points"
    return {"type": "fixed", "value": float(match.group(1)), "unit": unit} if kind == "stop" else {
        "type": "fixed_target", "value": float(match.group(1)) * (4 if unit == "points" else 1), "unit": "ticks",
    }


def _card(title, url, text):
    # A literal target expressed in points converts to MNQ ticks at four ticks/point.
    rule = _number_rule(text)
    stop, target = _distance(text, "stop"), _distance(text, "target")
    markets = re.findall(r"\bMNQ\b|\bNQ\s+futures?\b|\bNasdaq(?:[- ]100)?\s+futures?\b|\bMicro E-mini Nasdaq\b", text, re.I)
    directions = set(re.findall(r"\b(buy|long|sell|short)\b", text.lower()))
    stop_position = re.search(r"\b(?:stop(?:[- ]loss)?|risk)\b", text, re.I)
    entry_text = text[:stop_position.start()] if stop_position else text
    if (not rule or not stop or not target or not markets or len(directions) != 1
            or re.search(r"\b(?:and|or|while|unless|only if)\b", entry_text, re.I)
            or re.search(r"\b(?:RSI|MACD|VWAP|volume|moving average|EMA|SMA|prior high|prior low|trailing|breakeven|tomorrow|unless|except|avoid|never|not|only after)\b", text, re.I)
            or len(re.findall(r"\b(?:stop(?:[- ]loss)?|risk)\s*(?:of|at|=|:)?\s*\d", text, re.I)) != 1
            or len(re.findall(r"\b(?:take[- ]profit|target|profit target)\s*(?:of|at|=|:)?\s*\d", text, re.I)) != 1):
        return None
    if stop["unit"] == "points":
        stop["value"] *= 4
        stop["unit"] = "ticks"
    if target["unit"] == "points":
        target["value"] *= 4
    if not stop["value"].is_integer() or not target["value"].is_integer():
        return None
    direction = next(iter(directions)).lower()
    return proposal(title, url, rule, "long" if direction in ("buy", "long") else "short", stop,
                    {"type": "fixed_target", "value": target["value"], "unit": "ticks"})


def proposal(title, url, rule, side, stop, leave, origin="Source describes"):
    mechanism = (f"{origin} a {rule['field']}-threshold entry with fixed risk and a {leave['type'].replace('_', ' ')} exit. "
                 "Treat this as a proposal for independent validation.")
    return {
        "root": "MNQ", "source_url": url, "source_title": title[:1000], "mechanism": mechanism,
        "entry": {"side": side, "conditions": [rule]}, "stop": stop,
        "exit": leave,
        "data_requirements": f"{rule['timeframe']} MNQ bars with {rule['field']} and intrabar stop/target prices.",
        "data_available": True, "cost_hurdle": "Require positive net expectancy after fees and slippage.",
        "falsification": "Reject if stressed development net is nonpositive.",
        "closest_existing_idea": "Opening range breakout" if "opening15" in rule["field"] else "MNQ price threshold",
    }


def extract(title, url, text):
    """Return a normalized source record; card is None when rules are incomplete."""
    title = str(title or "").strip()[:1000]
    url = str(url or "").strip()
    text = str(text or "")[:MAX_BYTES]
    card = _card(title, url, text if text.startswith(title) else title + ". " + text)
    reason = "Explicit MNQ/Nasdaq direction, threshold, fixed stop, and target found." if card else \
        "No card: source text lacks explicit MNQ/Nasdaq direction, threshold, fixed stop, or target."
    return {"url": url, "title": title, "card": card, "reason": reason}


def discover(limit=20):
    """Search bounded free public feeds and return at most ``limit`` candidates.

    Individual source failures are skipped so one unavailable feed cannot block
    the others. Discovery never writes to Scout storage.
    """
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("limit must be an integer from 1 to 100")
    results, seen = [], set()
    per_source = math.ceil(limit / len(SOURCES))
    for name, endpoint, kind in SOURCES:
        try:
            raw = _get(endpoint)
            added = 0
            for title, url, text in _feed_candidates(kind, raw):
                if url in seen:
                    continue
                seen.add(url)
                results.append(dict(extract(title, url, text), provider=name, excerpt=text[:6000]))
                added += 1
                if len(results) >= limit:
                    return results
                if added >= per_source:
                    break
        except (OSError, urllib.error.URLError, ET.ParseError, ValueError, KeyError, TypeError) as exc:
            results.append({"url": endpoint, "title": name, "card": None,
                            "reason": f"Source unavailable: {type(exc).__name__}.", "error": True})
            if len(results) >= limit:
                return results
    return results
