from __future__ import annotations

import difflib
import re

_DIFF_HEADER_NOISE = {"expected", "received", "expected:", "received:"}
_STOPWORDS = {
    "const",
    "expect",
    "contain",
    "toContain",
    "toBe",
    "toEqual",
    "block",
    "fields",
    "inputs",
    "type",
    "code",
    "generate",
    "forever",
    "onStart",
    "true",
    "false",
    "while",
    "from",
    "import",
    "return",
    "function",
}


_BLOCK_TYPE_RE = re.compile(r"type:\s*['\"]([a-zA-Z0-9_-]+)['\"]")
_WORD_TOKEN_RE = re.compile(r"\b([a-zA-Z_][a-zA-Z0-9_]{3,})\b")
_LEFT_IDENT_RE = re.compile(r"[A-Za-z0-9_.]+$")
_RIGHT_IDENT_RE = re.compile(r"^[A-Za-z0-9_.]+")


def _extract_snippet_tokens(snippet: str) -> list[str]:
    tokens = [m for m in _BLOCK_TYPE_RE.findall(snippet) if m != "debug_print"]
    tokens.extend(m for m in _WORD_TOKEN_RE.findall(snippet) if m not in _STOPWORDS)
    return tokens


def extract_test_block_tokens(test_content: str, test_name: str, failure_text: str) -> list[str]:
    """Extract ordered domain/block identifiers belonging specifically to the failing test case."""
    keywords: list[str] = []
    short_name = test_name.split(">")[-1].strip() if test_name else ""
    if short_name and short_name in test_content:
        pos = test_content.find(short_name)
        next_it = re.search(r"\n\s*(?:it|test)\s*\(", test_content[pos + len(short_name) :])
        end_pos = (pos + len(short_name) + next_it.start()) if next_it else (pos + 450)
        keywords.extend(_extract_snippet_tokens(test_content[pos:end_pos]))

    keywords.extend(m for m in _BLOCK_TYPE_RE.findall(failure_text) if m != "debug_print")
    keywords.extend(m for m in _WORD_TOKEN_RE.findall(short_name) if m not in _STOPWORDS)
    return list(dict.fromkeys(keywords))


def _collect_diff_lines(failure_text: str) -> tuple[list[str], list[str]]:
    removed_lines: list[str] = []
    added_lines: list[str] = []
    for raw_line in failure_text.splitlines():
        if raw_line.startswith("-") and not raw_line.startswith("---"):
            cleaned = raw_line[1:].strip()
            if cleaned and cleaned.lower() not in _DIFF_HEADER_NOISE:
                removed_lines.append(cleaned)
        elif raw_line.startswith("+") and not raw_line.startswith("+++"):
            cleaned = raw_line[1:].strip()
            if cleaned and cleaned.lower() not in _DIFF_HEADER_NOISE:
                added_lines.append(cleaned)
    return removed_lines, added_lines


def _best_matching_line(exp: str, added_lines: list[str]) -> str | None:
    best_act = ""
    best_ratio = 0.0
    for act in added_lines:
        ratio = difflib.SequenceMatcher(None, exp, act).ratio()
        if ratio > best_ratio:
            best_ratio = ratio
            best_act = act
    return best_act if best_act and best_ratio >= 0.45 else None


def _extract_replace_pairs(best_act: str, exp: str) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    sm = difflib.SequenceMatcher(None, best_act, exp)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "replace":
            continue
        act_tok = best_act[i1:i2].strip(" ,;)'\"")
        exp_tok = exp[j1:j2].strip(" ,;)'\"")
        if act_tok and exp_tok and act_tok != exp_tok:
            pairs.append((act_tok, exp_tok))

        left = _LEFT_IDENT_RE.search(best_act[:i1])
        right = _RIGHT_IDENT_RE.search(best_act[i2:])
        exp_left = _LEFT_IDENT_RE.search(exp[:j1])
        exp_right = _RIGHT_IDENT_RE.search(exp[j2:])
        full_act = (
            (left.group(0) if left else "") + best_act[i1:i2] + (right.group(0) if right else "")
        ).strip(" .")
        full_exp = (
            (exp_left.group(0) if exp_left else "")
            + exp[j1:j2]
            + (exp_right.group(0) if exp_right else "")
        ).strip(" .")
        if full_act and full_exp and full_act != full_exp:
            pairs.append((full_act, full_exp))
    return pairs


def extract_expected_received_tokens(failure_text: str) -> list[tuple[str, str]]:
    """Extract (actual_token, expected_token) mismatch pairs from test runner output."""
    removed_lines, added_lines = _collect_diff_lines(failure_text)
    pairs: list[tuple[str, str]] = []
    for exp in removed_lines:
        best_act = _best_matching_line(exp, added_lines)
        if best_act is not None:
            pairs.extend(_extract_replace_pairs(best_act, exp))

    unique = list(dict.fromkeys(pairs))
    unique.sort(key=lambda pair: len(pair[0]), reverse=True)
    return unique


def _score_candidate_line(lines: list[str], idx: int, scope_tokens: list[str]) -> int:
    window = "".join(lines[max(0, idx - 6) : idx + 2])
    return sum(
        max(1, len(scope_tokens) - rank)
        for rank, tok in enumerate(scope_tokens[:8])
        if tok in window
    )


def find_best_scoped_line_replacement(
    source_text: str,
    pairs: list[tuple[str, str]],
    scope_tokens: list[str],
) -> tuple[int, str, str, str, str] | None:
    """Locate the highest-confidence (line_idx, old_line, new_line, act_tok, exp_tok)."""
    lines = source_text.splitlines(keepends=True)
    for act_tok, exp_tok in pairs:
        if act_tok not in source_text:
            continue
        best_idx: int | None = None
        best_score = -1
        for idx, line in enumerate(lines):
            if act_tok not in line:
                continue
            score = _score_candidate_line(lines, idx, scope_tokens)
            if score > best_score:
                best_score = score
                best_idx = idx
        if best_idx is not None:
            old_line = lines[best_idx]
            return best_idx, old_line, old_line.replace(act_tok, exp_tok, 1), act_tok, exp_tok
    return None
