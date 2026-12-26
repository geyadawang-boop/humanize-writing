# -*- coding: utf-8 -*-
"""guard_text.py — 受保护内容机械比对（humanize-writing skill）

用法:
    python -B scripts/guard_text.py 改前.md 改后.md
    python -B scripts/guard_text.py 改前.md 改后.md --json
    python -B scripts/guard_text.py 改前.md 改后.md --strict
    python -B scripts/guard_text.py 改前.md 改后.md --edit-lines 5:8 --strict
    python -B scripts/guard_text.py 改前.md 改后.md --allow 允许例外.json

比对 frontmatter、围栏代码、行内代码、链接目标、标题层级、表格结构、
有序列表条目数与显式 ID。另列否定、条件、时序和操作对象的用词差异，不判断事实、
语义、文学质量或作者身份；未列出不等于未改动。

默认报告式：即使有 hard 项也返回 0；--strict 时存在未登记的 hard 项
才返回 1。退出码 2 表示输入或参数错误。
"""
import argparse
import json
import re
import sys
from bisect import bisect_left
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ai_smell_lint as lint  # noqa: E402

FRONTMATTER_RE = re.compile(r"\A---\n(.*?)\n---[ \t]*(?:\n|$)", re.S)
INLINE_RE = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")
HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$", re.M)
LINK_RE = re.compile(r"\]\(([^)\n]*)\)")
REF_LINK_RE = re.compile(r"^[ \t]{0,3}\[[^\]\n]+\]:[ \t]*(\S+)", re.M)
HTML_URL_RE = re.compile(r"\b(?:href|src)\s*=\s*[\"']([^\"']+)[\"']", re.I)
ID_RE = re.compile(r"<[^>\n]*\bid\s*=\s*[\"']([^\"']+)[\"'][^>\n]*>", re.I)
ORDERED_RE = re.compile(r"^[ \t]*(\d+)[.)][ \t]+(.+?)[ \t]*$")


def _blank_spans(text, spans):
    """用空格遮罩区间，保留换行，避免代码内容被后续结构正则误抽。"""
    chars = list(text)
    for start, end in spans:
        for i in range(start, end):
            if chars[i] != "\n":
                chars[i] = " "
    return "".join(chars)


def _normalize_space(value):
    return re.sub(r"[ \t\u3000]+", " ", value).strip()


def _link_target(raw):
    raw = raw.strip()
    if raw.startswith("<") and ">" in raw:
        raw = raw[1:raw.index(">")]
    else:
        raw = re.split(r"[ \t]+[\"']", raw, maxsplit=1)[0]
    return raw.strip()


def _link_bindings(masked, original, line_at):
    definitions, definition_starts = {}, set()
    for m in re.finditer(r'^[ \t]{0,3}\[([^\]\n]+)\]:[ \t]*(\S+)', masked, re.M):
        definitions.setdefault(_normalize_space(original[m.start(1):m.end(1)]).casefold(), _link_target(m.group(2)))
        definition_starts.add(m.start(1) - 1)
    bindings = []
    pattern = re.compile(r'!?\[([^\]\n]+)\](?:\(([^)\n]*)\)|\[([^\]\n]*)\])?')
    for m in pattern.finditer(masked):
        if m.start() in definition_starts:  # definition, not a colon following an inline use
            continue
        label = _normalize_space(original[m.start(1):m.end(1)])
        if m.group(2) is not None:
            target = _link_target(m.group(2))
        else:
            ref = _normalize_space(original[m.start(3):m.end(3)] if m.group(3) else label).casefold()
            target = definitions.get(ref)
        if target:
            bindings.append({'label': label, 'value': target, 'line': line_at(m.start()),
                             'reference': m.group(2) is None})
    return bindings


def _yaml_keys(raw):
    keys = {}
    lines = raw.splitlines()
    for line in lines[1:-1]:
        m = re.match(r"^([A-Za-z0-9_-]+)[ \t]*:[ \t]*(.*)$", line)
        if m:
            keys[m.group(1)] = m.group(2).strip()
    return keys


def _table_cells(line, syntax):
    """Split unescaped structural pipes, then recover original cell text.

    The syntax mask hides inline-code pipes; escaped pipes remain cell content.
    Both strings have identical positions. Optional edge pipes are not cells.
    """
    pipes, slashes = [], 0
    for index, char in enumerate(syntax):
        if char == '|' and slashes % 2 == 0:
            pipes.append(index)
        slashes = slashes + 1 if char == '\\' else 0
    cuts = [-1] + pipes + [len(line)]
    cells = [line[left + 1:right].strip() for left, right in zip(cuts, cuts[1:])]
    if pipes and not line[:pipes[0]].strip():
        cells.pop(0)
    if pipes and not line[pipes[-1] + 1:].strip():
        cells.pop()
    return cells


def _table_block_boundary(line):
    return bool(re.match(r'^[ \t]{0,3}(?:#{1,6}(?:\s|$)|>|[-+*]\s|[0-9]+[.)]\s|<)', line)
                or re.fullmatch(r'[ \t]{0,3}(?:\*[ \t]*){3,}|[ \t]{0,3}(?:_[ \t]*){3,}|[ \t]{0,3}(?:-[ \t]*){3,}', line))


def _tables(source, syntax):
    # A header + delimiter row, not merely a line containing pipes, starts a
    # table. Recover inline code from source after using syntax for boundaries.
    lines = source.split('\n')
    masks = syntax.split('\n')
    out, i = [], 0
    while i + 1 < len(lines):
        # Ordinary raw HTML blocks do not enable Markdown tables until the block
        # ends. Most block tags end at a blank line; raw-text tags/comments have
        # explicit terminators. This is a conservative subset, not a DOM parser.
        html = re.match(r'^[ \t]{0,3}<(script|pre|style|textarea)(?:\s|>)', lines[i], re.I)
        if html or re.match(r'^[ \t]{0,3}<!--', lines[i]):
            end = ('</' + html.group(1) + '>') if html else '-->'
            while i < len(lines):
                done = end.lower() in lines[i].lower()
                i += 1
                if done: break
            continue
        if re.match(r'^[ \t]{0,3}</?(?:div|table|section|article|details|summary|p|ul|ol|li|blockquote|figure|header|footer|nav|main|aside|h[1-6])(?:\s|/?>)', lines[i], re.I):
            while i < len(lines) and lines[i].strip(): i += 1
            continue
        if '|' not in masks[i] and '|' not in masks[i + 1]:
            i += 1
            continue
        header = _table_cells(lines[i], masks[i])
        delimiter = _table_cells(lines[i + 1], masks[i + 1])
        if (not lines[i].strip() or _table_block_boundary(masks[i]) or re.match(r'^(?: {4}| {0,3}\t)', lines[i])
                or re.match(r'^(?: {4}| {0,3}\t)', lines[i + 1])
                or not header or len(header) != len(delimiter)
                or not all(re.fullmatch(r':?-+:?', cell) for cell in delimiter)):
            i += 1
            continue
        start, width = i, len(header)
        canonical_delimiter = [(':' if cell.startswith(':') else '') + '---'
                               + (':' if cell.endswith(':') else '') for cell in delimiter]
        rows = [header, canonical_delimiter]
        i += 2
        while i < len(lines) and lines[i].strip():
            if _table_block_boundary(masks[i]):
                break
            cells = _table_cells(lines[i], masks[i])
            # GFM fills missing body cells and ignores cells past header width.
            rows.append((cells + [''] * width)[:width])
            i += 1
        out.append({'line': start + 1, 'rows': rows})
    return out


def _ordered_lists(masked):
    lines = masked.split("\n")
    out, i = [], 0
    while i < len(lines):
        if not ORDERED_RE.match(lines[i]):
            i += 1
            continue
        start = i
        items = []
        while i < len(lines):
            m = ORDERED_RE.match(lines[i])
            if not m:
                break
            items.append(_normalize_space(m.group(2)))
            i += 1
        out.append({"line": start + 1, "items": items})
    return out


def _extract(text):
    # Every mask preserves newlines and positions. Index once instead of scanning
    # the full prefix again for every heading/link/code/ID in structured long docs.
    newlines = [i for i, char in enumerate(text) if char == '\n']
    line_at = lambda pos: bisect_left(newlines, pos) + 1
    frontmatter = {"status": "absent", "raw": None, "keys": {}}
    spans = []
    match = FRONTMATTER_RE.match(text)
    if match:
        raw = match.group(0).rstrip("\n")
        frontmatter = {
            "status": "present",
            "raw": raw,
            "keys": _yaml_keys(raw),
        }
        spans.append((0, match.end()))
    elif text.startswith("---\n"):
        frontmatter = {"status": "unclosed", "raw": None, "keys": {}}

    code_blocks = []
    for start, stop, info, body in lint.fenced_blocks(text):
        code_blocks.append({
            "value": (info, body.rstrip("\n")),
            "info": info,
            "line": line_at(start),
        })
        spans.append((start, stop))
    masked = _blank_spans(text, spans)

    table_source = masked
    inline_code, inline_spans = [], []
    for m in INLINE_RE.finditer(masked):
        inline_code.append({"value": m.group(2), "line": line_at(m.start())})
        inline_spans.append((m.start(), m.end()))
    masked = _blank_spans(masked, inline_spans)

    headings = []
    for m in HEADING_RE.finditer(masked):
        headings.append({
            "level": len(m.group(1)),
            "text": _normalize_space(m.group(2)),
            "line": line_at(m.start()),
        })

    link_bindings = _link_bindings(masked, text, line_at)
    # Keep inline targets (including empty-alt images) and standalone reference
    # definitions protected. Resolved uses are checked separately, without
    # counting a definition twice or rejecting equivalent inline/ref rewrites.
    link_targets = []
    for pattern in (LINK_RE, REF_LINK_RE):
        for m in pattern.finditer(masked):
            target = _link_target(m.group(1))
            if target:
                link_targets.append({'value': target, 'line': line_at(m.start())})
    for m in HTML_URL_RE.finditer(masked):
        target = _link_target(m.group(1))
        if target:
            link_targets.append({"value": target, "line": line_at(m.start())})

    return {
        "review_text": re.sub(r"https?://[^\s<>，。！？；]+", " ", LINK_RE.sub("]", masked)),
        "frontmatter": frontmatter,
        "code_blocks": code_blocks,
        "inline_code": inline_code,
        "headings": headings,
        "link_targets": link_targets,
        "link_bindings": link_bindings,
        "tables": _tables(table_source, masked),
        "ordered_lists": _ordered_lists(masked),
        "explicit_ids": [
            {"value": m.group(1), "line": line_at(m.start())}
            for m in ID_RE.finditer(masked)
        ],
    }


def _missing(before_items, after_items, key):
    after_counts = Counter(key(item) for item in after_items)
    lost = []
    for item in before_items:
        value = key(item)
        if after_counts[value] > 0:
            after_counts[value] -= 1
        else:
            lost.append(item)
    return lost


def _added(before_items, after_items, key):
    before_counts = Counter(key(item) for item in before_items)
    new = []
    for item in after_items:
        value = key(item)
        if before_counts[value] > 0:
            before_counts[value] -= 1
        else:
            new.append(item)
    return new


def _compare_frontmatter(before, after):
    hard, added = [], []
    payload = {"status": before["status"], "keys_removed": [], "keys_added": [], "keys_changed": []}
    b_status, a_status = before["status"], after["status"]
    if b_status == "unclosed" or a_status == "unclosed":
        hard.append({
            "kind": "frontmatter",
            "detail": "frontmatter 未闭合",
            "line_before": 1,
        })
        return hard, added, payload
    if b_status == "absent" and a_status == "absent":
        return hard, added, payload
    if b_status == "present" and a_status == "absent":
        hard.append({
            "kind": "frontmatter",
            "detail": "frontmatter 丢失",
            "line_before": 1,
        })
        payload["status"] = "lost"
        payload["keys_removed"] = sorted(before["keys"])
        return hard, added, payload
    if b_status == "absent" and a_status == "present":
        added.append({
            "kind": "frontmatter",
            "detail": "新增 frontmatter",
            "line_after": 1,
        })
        payload["status"] = "added"
        return hard, added, payload
    if before["raw"] == after["raw"]:
        payload["status"] = "same"
        return hard, added, payload

    b_keys, a_keys = before["keys"], after["keys"]
    removed = sorted(set(b_keys) - set(a_keys))
    new_keys = sorted(set(a_keys) - set(b_keys))
    changed = sorted(k for k in set(b_keys) & set(a_keys) if b_keys[k] != a_keys[k])
    payload.update({
        "status": "changed",
        "keys_removed": removed,
        "keys_added": new_keys,
        "keys_changed": changed,
    })
    parts = []
    if removed:
        parts.append("删除键 " + "、".join(removed))
    if new_keys:
        parts.append("新增键 " + "、".join(new_keys))
    if changed:
        parts.append("修改键 " + "、".join(changed))
    detail = "frontmatter 改变"
    if parts:
        detail += "：" + "；".join(parts)
    hard.append({"kind": "frontmatter", "detail": detail, "line_before": 1})
    return hard, added, payload


def _compare_headings(before, after):
    hard, soft, added = [], [], []
    payload = {"lost": [], "level_changed": [], "reordered": []}
    by_text = {}
    for index, heading in enumerate(after):
        by_text.setdefault(heading["text"], []).append(index)
    used = set()
    matched_indices = []
    for heading in before:
        candidates = [i for i in by_text.get(heading["text"], []) if i not in used]
        if not candidates:
            hard.append({
                "kind": "heading",
                "detail": "标题丢失：%s" % heading["text"],
                "line_before": heading["line"],
            })
            payload["lost"].append(heading["text"])
            continue
        index = candidates[0]
        used.add(index)
        matched_indices.append(index)
        if after[index]["level"] != heading["level"]:
            hard.append({
                "kind": "heading",
                "detail": "标题层级改变：%s（H%d → H%d）" % (
                    heading["text"], heading["level"], after[index]["level"]),
                "line_before": heading["line"],
                "line_after": after[index]["line"],
            })
            payload["level_changed"].append({
                "text": heading["text"],
                "before": heading["level"],
                "after": after[index]["level"],
            })
    if matched_indices != sorted(matched_indices):
        soft.append({
            "kind": "heading_order",
            "detail": "标题顺序变化（标题仍存在，未丢失）",
            "line_before": before[0]["line"],
        })
        payload["reordered"] = [h["text"] for h in before]
    for index, heading in enumerate(after):
        if index not in used:
            added.append({
                "kind": "heading",
                "detail": "新增标题：%s" % heading["text"],
                "line_after": heading["line"],
            })
    return hard, soft, added, payload


def _compare_tables(before, after):
    hard, soft, added, payload = [], [], [], []
    remaining_old, remaining_new = set(range(len(before))), set(range(len(after)))
    pairs = []
    # Match unchanged tables first, then unique surviving headers. Insertion or
    # reordering must not shift every following table onto a different partner.
    for exact, key in ((True, lambda table: tuple(tuple(row) for row in table['rows'])),
                       (False, lambda table: tuple(table['rows'][0]))):
        old_keys, new_keys = {}, {}
        for i in sorted(remaining_old): old_keys.setdefault(key(before[i]), []).append(i)
        for i in sorted(remaining_new): new_keys.setdefault(key(after[i]), []).append(i)
        for value in old_keys.keys() & new_keys.keys():
            old_ids, new_ids = old_keys[value], new_keys[value]
            if exact or len(old_ids) == len(new_ids) == 1:
                for old_id, new_id in zip(old_ids, new_ids):
                    pairs.append((old_id, new_id))
                    remaining_old.remove(old_id)
                    remaining_new.remove(new_id)
    if len(remaining_old) == len(remaining_new) == 1:
        pairs.append((remaining_old.pop(), remaining_new.pop()))
    elif remaining_old and remaining_new:
        old_shapes = Counter((len(before[i]['rows']), len(before[i]['rows'][0])) for i in remaining_old)
        new_shapes = Counter((len(after[i]['rows']), len(after[i]['rows'][0])) for i in remaining_new)
        if old_shapes == new_shapes:
            soft.append({'kind': 'table_cells',
                         'detail': '存在重复表头或多表改名，无法可靠配对；剩余表数量及行列形状一致，单元格需人工核对',
                         'line_before': before[min(remaining_old)]['line']})
            payload.append({'status': 'ambiguous_same_shape', 'tables_before': len(remaining_old),
                            'tables_after': len(remaining_new), 'reason': '无法唯一配对，但未见数量或形状损失'})
            remaining_old.clear()
            remaining_new.clear()
        else:
            hard.append({'kind': 'table', 'detail': '存在表头重复或多表改名，无法可靠配对且行列形状或数量不同；需人工核对结构',
                         'line_before': before[min(remaining_old)]['line']})
    for old_index, new_index in sorted(pairs):
        index = old_index
        old, new = before[old_index], after[new_index]
        old_cols = len(old["rows"][0])
        new_cols = len(new["rows"][0])
        status = "ok"
        if old_cols != new_cols:
            status = "columns_changed"
            hard.append({
                "kind": "table",
                "detail": "第 %d 个表格列数改变：%d → %d" % (index + 1, old_cols, new_cols),
                "line_before": old["line"],
                "line_after": new["line"],
            })
        if len(old["rows"]) > len(new["rows"]):
            status = "row_lost"
            hard.append({
                "kind": "table",
                "detail": "第 %d 个表格行数减少：%d → %d" % (
                    index + 1, len(old["rows"]), len(new["rows"])),
                "line_before": old["line"],
                "line_after": new["line"],
            })
        elif len(old["rows"]) < len(new["rows"]):
            status = "added_rows"
            added.append({
                "kind": "table",
                "detail": "第 %d 个表格新增 %d 行" % (
                    index + 1, len(new["rows"]) - len(old["rows"])),
                "line_after": new["line"],
            })
        lost_rows = Counter(tuple(row) for row in old['rows']) - Counter(tuple(row) for row in new['rows'])
        if lost_rows and len(old['rows']) <= len(new['rows']):
            if status == 'ok':
                status = 'cells_changed'
            soft.append({
                "kind": "table_cells",
                "detail": "第 %d 个表格有旧行未原样保留（可能改单元格或替换行；需逐项核对）" % (index + 1),
                "line_before": old["line"],
                "line_after": new["line"],
            })
        payload.append({
            "index": index + 1,
            "rows_before": len(old["rows"]),
            "rows_after": len(new["rows"]),
            "columns_before": old_cols,
            "columns_after": new_cols,
            "status": status,
        })
    if remaining_old:
        hard.append({
            "kind": "table",
            "detail": "有 %d 个旧表未找到对应表（原 %d，改后 %d）" % (len(remaining_old), len(before), len(after)),
            "line_before": before[min(remaining_old)]["line"],
        })
    if remaining_new:
        added.append({
            "kind": "table",
            "detail": "新增或无法配对 %d 个表格" % len(remaining_new),
            "line_after": after[min(remaining_new)]["line"],
        })
    return hard, soft, added, payload


def _compare_ordered(before, after):
    hard, soft, added = [], [], []
    payload = []
    for index in range(min(len(before), len(after))):
        old, new = before[index], after[index]
        status = "ok"
        if len(old["items"]) > len(new["items"]):
            status = "items_lost"
            hard.append({
                "kind": "ordered_list",
                "detail": "第 %d 个有序列表条目减少：%d → %d" % (
                    index + 1, len(old["items"]), len(new["items"])),
                "line_before": old["line"],
                "line_after": new["line"],
            })
        elif len(old["items"]) < len(new["items"]):
            status = "added_items"
            added.append({
                "kind": "ordered_list",
                "detail": "第 %d 个有序列表新增 %d 条" % (
                    index + 1, len(new["items"]) - len(old["items"])),
                "line_after": new["line"],
            })
        if len(old["items"]) == len(new["items"]) and old["items"] != new["items"]:
            status = "text_changed"
            soft.append({
                "kind": "ordered_list_text",
                "detail": "第 %d 个有序列表条目文本变化（条目数未变）" % (index + 1),
                "line_before": old["line"],
                "line_after": new["line"],
            })
        payload.append({
            "index": index + 1,
            "items_before": len(old["items"]),
            "items_after": len(new["items"]),
            "status": status,
        })
    if len(before) > len(after):
        hard.append({
            "kind": "ordered_list",
            "detail": "有序列表数量减少：%d → %d" % (len(before), len(after)),
            "line_before": before[len(after)]["line"],
        })
    elif len(before) < len(after):
        added.append({
            "kind": "ordered_list",
            "detail": "新增 %d 个有序列表" % (len(after) - len(before)),
            "line_after": after[len(before)]["line"],
        })
    return hard, soft, added, payload


# Surface markers only. Compare changed lines after removing exact matches;
# never infer a contradiction or require one-to-one paragraph alignment.
_REVIEW_MARKERS = {
    "polarity": ("否定", re.compile(
        r"(?:请勿|切勿|禁止|无须|无需|不用|不能|不可|不得|不要|不再|(?<!分)别)(?:再)?"
        r"(?:提交|重传|上传|寄件|取件|发放|下载|重试|按下|点击|关闭|开启|删除|打开|出发|操作|办理|付款|取消)"
        r"|不得不|无须|不用|不(?:能|要|可|应|得|必|会|再|是|允许|支持|建议|适用|需要|超过|低于|高于|存在|同意|少于)"
        r"|禁止|严禁|请勿|切勿|勿将|无需|无法|没有|尚未|未能|未发现|未见|并非|(?<![a-z])(?:not|never|cannot|no|without)\b", re.I | re.ASCII)),
    "condition": ("条件与范围", re.compile(
        r"仅限|仅当|只在|只能|只有|只要|除非|前提是|如果|至少|至多|最多|所有|每位|部分|平均|可能|"
        r"必须|方可|才可|可选|须经|"
        r"(?<![\d.])\d+(?:\.\d+)?[ \t]*(?:[A-Za-z%％]{1,8}|[万亿千百]?[人元件次台份天年月日周张米克吨]|公斤|分钟|小时)?以[上下内外]|"
        r"\b(?:if|unless|only|all|some|may|must|average)\b", re.I | re.ASCII)),
    "timing": ("时间顺序", re.compile(
        r"此前|此后|[之以](?:前|后)|(?:完成|通过|结束|生效|到账|签收|提交|安装|登录|付款|上传|确认|审核|启动|保存)[前后]"
        r"|\b(?:before|after|until)\b", re.I | re.ASCII)),
    "action": ("操作对象", re.compile(
        r"(?:点击|单击|选择|按下|勾选|轻触|双击|操作|(?<![零〇一二三四五六七八九十两几\d])点|按(?!照)|\b(?:click|select|press)\b)[\s\u3000\u00a0]*"
        r"(?:[“「【\"‘]([^”」】\"’\n]{1,36})[”」】\"’]|(提交|重试|取消|保存|删除|确认|返回|下载|上传))",
        re.I | re.ASCII)),
}


def _marker_changes(before, after):
    left, right = before.splitlines(), after.splitlines()
    if left == right:
        return []

    def changed(lines, other):
        remaining = Counter(other)
        for number, line in enumerate(lines, 1):
            if remaining[line]:
                remaining[line] -= 1
            elif line.strip():
                yield number, line

    def occurrences(lines, pattern):
        for number, line in lines:
            for match in pattern.finditer(line):
                yield (_normalize_space(match[match.lastindex or 0]), number)

    old = list(changed(left, right))
    new = list(changed(right, left))
    notes = []
    for kind, (label, pattern) in _REVIEW_MARKERS.items():
        a = list(occurrences(old, pattern))
        b = list(occurrences(new, pattern))
        # Show the first different position in each sequence, including swaps
        # where the set of words did not change. Do not pair unrelated lines.
        i = 0
        while i < min(len(a), len(b)) and a[i][0] == b[i][0]:
            i += 1
        if i == len(a) == len(b):
            continue
        item = {"kind": kind}
        parts = []
        for key, side, hits in (("line_before", "改前", a), ("line_after", "改后", b)):
            if i < len(hits):
                word, number = hits[i]
                item[key] = number
                parts.append("%s第 %d 行「%s」" % (side, number, word))
            else:
                parts.append(side + "无后续匹配")
        item["detail"] = "%s用词首处差异，%s。请回看上下文。" % (label, "，".join(parts))
        notes.append(item)
    return notes


def _check_edit_lines(before, after, span):
    """Compare untouched lines from their nearest end, even after a length change."""
    if not re.fullmatch(r"[1-9][0-9]{0,8}:[1-9][0-9]{0,8}", span):
        raise ValueError("--edit-lines 应为起行:止行，行号从 1 开始")
    first, last = map(int, span.split(":"))
    old = before.splitlines(keepends=True)
    new = after.splitlines(keepends=True)
    if not first <= last <= len(old):
        raise ValueError("--edit-lines 范围无效，原稿共 %d 行" % len(old))

    issues = []
    for i in range(first - 1):
        if i >= len(new) or old[i] != new[i]:
            issues.append({"kind": "edit_scope", "line_before": i + 1,
                           "detail": "授权区间之前的原文不匹配（从开头核对）"})
            break
    for offset in range(1, len(old) - last + 1):
        # A repeated line cannot count toward both the prefix and the suffix.
        if len(new) - offset < first - 1 or old[-offset] != new[-offset]:
            issues.append({"kind": "edit_scope", "line_before": len(old) - offset + 1,
                           "detail": "授权区间之后的原文不匹配（从末尾核对）"})
            break
    return issues


def compare(before_text, after_text, edit_lines=None):
    before = _extract(before_text)
    after = _extract(after_text)
    hard, soft, added = [], _marker_changes(before["review_text"], after["review_text"]), []

    if edit_lines is not None:
        hard.extend(_check_edit_lines(before_text, after_text, edit_lines))

    part_hard, part_added, fm_payload = _compare_frontmatter(
        before["frontmatter"], after["frontmatter"])
    hard.extend(part_hard)
    added.extend(part_added)

    part_hard, part_soft, part_added, head_payload = _compare_headings(
        before["headings"], after["headings"])
    hard.extend(part_hard)
    soft.extend(part_soft)
    added.extend(part_added)

    code_lost = _missing(before["code_blocks"], after["code_blocks"], key=lambda x: x["value"])
    for item in code_lost:
        hard.append({
            "kind": "code_block",
            "detail": "围栏代码块丢失或内容改变（%s）" % (item["info"] or "无语言标记"),
            "line_before": item["line"],
        })
    code_new = _added(before["code_blocks"], after["code_blocks"], key=lambda x: x["value"])
    for item in code_new:
        added.append({
            "kind": "code_block",
            "detail": "新增或改写后的代码块（%s）" % (item["info"] or "无语言标记"),
            "line_after": item["line"],
        })

    inline_lost = _missing(before["inline_code"], after["inline_code"], key=lambda x: x["value"])
    for item in inline_lost:
        hard.append({
            "kind": "inline_code",
            "detail": "行内代码丢失：%s" % item["value"][:80],
            "line_before": item["line"],
        })
    inline_new = _added(before["inline_code"], after["inline_code"], key=lambda x: x["value"])
    for item in inline_new:
        added.append({
            "kind": "inline_code",
            "detail": "新增或改写后的行内代码：%s" % item["value"][:80],
            "line_after": item["line"],
        })

    # Anchor wording may change, but a surviving label must keep its target
    # multiset. This catches swaps even when the global URL multiset is unchanged.
    old_by_label, new_by_label = {}, {}
    for item in before['link_bindings']:
        old_by_label.setdefault(item['label'], []).append(item)
    for item in after['link_bindings']:
        new_by_label.setdefault(item['label'], []).append(item)
    for label in sorted(old_by_label.keys() & new_by_label.keys()):
        old, new = old_by_label[label], new_by_label[label]
        old_counts = Counter(x['value'] for x in old)
        new_counts = Counter(x['value'] for x in new)
        # Pure additions or label renames may add/remove a binding. Reassignment
        # requires both a lost and a gained target under the surviving label.
        if (old_counts - new_counts) and (new_counts - old_counts):
            hard.append({'kind': 'link_association',
                         'detail': '链接标签与目标的对应关系改变：' + label,
                         'line_before': old[0]['line'], 'line_after': new[0]['line']})

    for item in _missing(before['link_bindings'], after['link_bindings'], key=lambda x: x['value']):
        if item['reference']:
            hard.append({'kind': 'link_target', 'detail': '引用链接用途丢失或目标改变：' + item['value'],
                         'line_before': item['line']})

    link_lost = _missing(before["link_targets"], after["link_targets"], key=lambda x: x["value"])
    for item in link_lost:
        hard.append({
            "kind": "link_target",
            "detail": "链接目标丢失：%s" % item["value"],
            "line_before": item["line"],
        })
    link_new = _added(before["link_targets"], after["link_targets"], key=lambda x: x["value"])
    for item in link_new:
        added.append({
            "kind": "link_target",
            "detail": "新增链接目标：%s" % item["value"],
            "line_after": item["line"],
        })

    id_lost = _missing(before["explicit_ids"], after["explicit_ids"], key=lambda x: x["value"])
    for item in id_lost:
        hard.append({
            "kind": "explicit_id",
            "detail": "显式 ID 丢失：%s" % item["value"],
            "line_before": item["line"],
        })
    id_new = _added(before["explicit_ids"], after["explicit_ids"], key=lambda x: x["value"])
    for item in id_new:
        added.append({
            "kind": "explicit_id",
            "detail": "新增显式 ID：%s" % item["value"],
            "line_after": item["line"],
        })

    part_hard, part_soft, part_added, table_payload = _compare_tables(
        before["tables"], after["tables"])
    hard.extend(part_hard)
    soft.extend(part_soft)
    added.extend(part_added)

    part_hard, part_soft, part_added, ordered_payload = _compare_ordered(
        before["ordered_lists"], after["ordered_lists"])
    hard.extend(part_hard)
    soft.extend(part_soft)
    added.extend(part_added)

    def brief_code(item):
        return "%s（第 %d 行）" % (item["info"] or "无语言标记", item["line"])

    return {
        "tool": "guard_text",
        "status": "changed" if hard else "ok",
        "summary": {
            "hard": len(hard),
            "soft": len(soft),
            "added": len(added),
            "allowed": 0,
        },
        "frontmatter": fm_payload,
        "protected": {
            "code_blocks": {
                "lost": [brief_code(item) for item in code_lost],
                "added": [brief_code(item) for item in code_new],
            },
            "inline_code": {
                "lost": [item["value"][:80] for item in inline_lost],
                "added": [item["value"][:80] for item in inline_new],
            },
            "link_targets": {
                "lost": [item["value"] for item in link_lost],
                "added": [item["value"] for item in link_new],
            },
            "headings": head_payload,
            "tables": table_payload,
            "ordered_lists": ordered_payload,
            "explicit_ids": {
                "lost": [item["value"] for item in id_lost],
                "added": [item["value"] for item in id_new],
            },
        },
        "hard": hard,
        "soft": soft,
        "added": added,
        "note": "只比对可识别的结构与部分用词，不判断事实、语义与作者身份；未列出不等于未改动。",
    }


def _apply_allow(hard, rules):
    allowed, kept = [], []
    for item in hard:
        match = None
        for rule in rules:
            if not isinstance(rule, dict) or rule.get("kind") != item["kind"]:
                continue
            value = str(rule.get("value", ""))
            if value and value not in item.get("detail", ""):
                continue
            match = rule
            break
        if match is None:
            kept.append(item)
        else:
            entry = dict(item)
            entry["allowed"] = str(match.get("reason", ""))
            allowed.append(entry)
    return kept, allowed


def _truncate(value, limit=100):
    value = str(value)
    return value if len(value) <= limit else value[:limit] + "…"


def observation_text(item):
    if item["kind"] in _REVIEW_MARKERS:
        return item["detail"]
    return "第 %s 行：%s" % (item.get("line_before", "?"), item["detail"])


def format_text(result):
    lines = []
    summary = result["summary"]
    if not result["hard"] and not result["soft"] and not result["added"] and not summary["allowed"]:
        lines.append("受保护内容：未发现丢失或结构改变。")
    else:
        head = "受保护内容：丢失/改变 %d 项、观察 %d 项、新增 %d 项" % (
            summary["hard"], summary["soft"], summary["added"])
        if summary["allowed"]:
            head += "（已登记例外 %d 项）" % summary["allowed"]
        lines.append(head)
        for item in result["hard"]:
            lines.append("  [hard] %s 第 %s 行：%s" % (
                item["kind"], item.get("line_before", "?"), _truncate(item["detail"])))
        for item in result.get("allowed", []):
            lines.append("  [allowed] %s 第 %s 行：%s" % (
                item["kind"], item.get("line_before", "?"), _truncate(item["detail"])))
        for item in result["soft"]:
            lines.append("  [soft] %s %s" % (item["kind"], observation_text(item)))
        for item in result["added"]:
            lines.append("  [add]  %s 第 %s 行：%s" % (
                item["kind"], item.get("line_after", "?"), _truncate(item["detail"])))
    lines.append(result["note"])
    return "\n".join(lines)


def load_allow(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    rules = data.get("allow") if isinstance(data, dict) else data
    if not isinstance(rules, list):
        raise ValueError("allow 文件需要 {\"allow\": [...]} 或直接给数组")
    return rules


def main(argv=None):
    ap = argparse.ArgumentParser(description="受保护内容机械比对")
    ap.add_argument("before", help="改前文本")
    ap.add_argument("after", help="改后文本")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--strict", action="store_true", help="存在未登记 hard 项时返回 1")
    ap.add_argument("--allow", help="允许例外 JSON：{\"allow\": [{\"kind\":…, \"value\":…, \"reason\":…}]}")
    ap.add_argument("--edit-lines", metavar="START:END", action="append",
                    help="只允许改原稿的一段连续行（含首尾，空行计入），区间外不一致列为 hard")
    args = ap.parse_args(argv)
    if args.edit_lines and len(args.edit_lines) > 1:
        ap.error("--edit-lines 只能指定一个区间")

    try:
        before_text = lint.read_text(args.before)
        after_text = lint.read_text(args.after)
    except (OSError, UnicodeError) as exc:
        print("无法读取输入: %s" % exc, file=sys.stderr)
        return 2

    rules = []
    if args.allow:
        try:
            rules = load_allow(args.allow)
        except (OSError, ValueError) as exc:
            print("无法读取 allow 文件: %s" % exc, file=sys.stderr)
            return 2

    try:
        result = compare(before_text, after_text, args.edit_lines[0] if args.edit_lines else None)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if args.edit_lines:
        result["note"] = "已核对原稿第 %s 行区间外的文本（统一换行符）。" % args.edit_lines[0] + result["note"]
    if rules:
        result["hard"], allowed = _apply_allow(result["hard"], rules)
        result["summary"]["hard"] = len(result["hard"])
        result["summary"]["allowed"] = len(allowed)
        result["allowed"] = allowed
        result["status"] = "changed" if result["hard"] else "ok"

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(format_text(result))

    if args.strict and result["hard"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
