# -*- coding: utf-8 -*-
"""compare_report.py — 改前/改后对比报告（humanize-writing skill）

用法:
    python scripts/compare_report.py 改前.md 改后.md
    python scripts/compare_report.py 改前.md 改后.md --format html --out 报告.html
    python scripts/compare_report.py 改前.md 改后.md --genre academic --language zh
    python scripts/compare_report.py 改前.md 改后.md --semantic 判读.json
    python scripts/compare_report.py 原稿.md 甲稿.md --variant 乙稿.md --variant 丙稿.md

同一规则集分别评改前、改后两稿，输出一份对比报告：
    一、指标前后对比（分数、加权命中合计、条目数、字数、句数、段数、平均句长）
    二、改前命中分级清单（加权项 / 零权重观察，逐条标注改后规则家族线索与证据配对边界）
    三、逐段对照（删除用删除线，新增用粗体或 <ins>）
    四、语义候选与人工判读（可选 --semantic 合并判读 JSON）
    五、受保护内容核对（frontmatter/代码/链接/标题/表格/ID 的机械比对）

分数口径与 ai_smell_lint.py 完全一致：只表示本规则集的加权命中，不判作者身份、
文学质量或外部检测结果；仅两稿可评分且语言/实际规则范围一致时比较数值，
不可评分或不同口径不报告改善；英文按 ASCII 词形近似计词。仍要按问题逐条核读。
"""
import argparse
import difflib
import html
import json
import re
import os
import stat
import uuid
import shutil
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ai_smell_lint as lint  # noqa: E402
import guard_text as guard  # noqa: E402

STATUS_TAGS = ("[概览]", "[genre]", "[短文本]")
DEFAULT_OUT = "改前改后对比报告"


def tag_of(message):
    m = re.match(r"^(\[[^\]]+\])", message)
    return m.group(1) if m else message[:12]


def profile(text, genre, language):
    """与 lint 同一口径评估一遍，并取出报告需要的派生量。"""
    issues, status, score = lint.evaluate(text, genre, language,
                                          fingerprint=True, candidates=True)
    body = lint.strip_markdown(text)
    chars, words = lint.chinese_len(body), lint.ascii_word_len(body)
    scope = language if language != 'auto' else (
        'zh' if chars >= lint.MIN_CHARS else 'mixed_unconfirmed' if chars and words
        else 'ascii' if words else 'unconfirmed')
    rule_scope = 'chinese_full' if chars >= lint.MIN_CHARS else 'wordlist'
    count = lint.ascii_word_len if scope in ('en', 'ascii') else (
        (lambda value: lint.chinese_len(value) + lint.ascii_word_len(value)) if scope in ('mixed', 'mixed_unconfirmed')
        else lint.chinese_len)
    # Preserve internal periods in decimals, domains, initials and versions.
    source_sents = lint.sentences(body) if scope == 'zh' else re.split(
        r'[!?。！？；;…]+|\n\s*\n|(?<!\b[A-Za-z]\.[A-Za-z])(?<!\bMr)(?<!\bMs)(?<!\bDr)'
        r'(?<!\bMrs)(?<!\.)\.+(?![A-Za-z0-9_./\\-])', body)
    lens = [count(value) for value in source_sents if count(value)]
    paras = lint.paragraphs(body) if scope == 'zh' else [p for p in lint.raw_paragraphs(body) if count(p)]
    weighted = [(w, m) for w, m in issues if w]
    observed = [(w, m) for w, m in issues if not w and tag_of(m) not in STATUS_TAGS]
    return {
        "score": score if status == "ok" else None,
        "language_scope": scope,
        "rule_scope": rule_scope,
        "ascii_words": words,
        "status": status,
        "label": lint.label_of(score, status),
        "chars": lint.chinese_len(body),
        "sentences": len(lens),
        "paragraphs": len(paras),
        "mean_len": (sum(lens) / float(len(lens))) if lens else 0.0,
        "weight_total": sum(w for w, _ in weighted),
        "weighted_n": len(weighted),
        "weighted": weighted,
        "observed": observed,
        "issues": issues,
    }


def comparable(before, after):
    return (before['status'] == after['status'] == 'ok'
            and before['language_scope'] == after['language_scope']
            and before['rule_scope'] == after['rule_scope'])


def conclusion(before, after):
    if not comparable(before, after):
        return ('不作数值改善比较：改前 %s（%s/%s），改后 %s（%s/%s）；只保留线索与结构观察，'
                '未检出不代表已解决。' % (before['status'], before['language_scope'], before['rule_scope'],
                                     after['status'], after['language_scope'], after['rule_scope']))
    return ('静态线索分 %d → %d，加权命中合计 %d → %d；分数变化不等于质量改善。'
            % (before['score'], after['score'], before['weight_total'], after['weight_total']))


def metric_rows(before, after):
    rows = [
        ("静态写作线索分", "score", 0),
        ("加权命中合计", "weight_total", 0),
        ("加权命中条目", "weighted_n", 0),
        ("有效中文字", "chars", 0),
        ("句数", "sentences", 0),
        ("段数", "paragraphs", 0),
        ("ASCII 词数（声明英文时计词）", "ascii_words", 0),
        ("平均句长（%s）" % {'en': '词/句', 'ascii': 'ASCII词形/句（语言未确认）',
                           'mixed': '中文字+ASCII词/句', 'mixed_unconfirmed': '中文字+ASCII词/句（语言未确认）'}.get(
            before['language_scope'], '中文字/句') if before['language_scope'] == after['language_scope']
         else "平均句长（两稿计量单位不同）", "mean_len", 1),
    ]
    can_compare = comparable(before, after)
    out = []
    for label, key, digits in rows:
        old, new = before[key], after[key]
        delta = new - old if old is not None and new is not None else None
        if not can_compare and key in ('score', 'weight_total', 'weighted_n', 'mean_len'):
            delta = None
        out.append((label, old, new, delta, digits))
    return out


def _num(value, digits):
    return '不评分' if value is None else ("%." + str(digits) + "f") % value


def metric_change(delta, digits):
    if delta is None:
        return '不比较'
    if delta == 0:
        return '持平'
    return ('+' if delta > 0 else '') + _num(delta, digits)


def _word_rule_key(message):
    match = re.match(r"^(\[(?:AI 词|英文 AI 词)\]) '(.+?)' × [0-9]+", message)
    if not match:
        return None
    tag, word = match.groups()
    return tag, word.casefold() if tag == '[英文 AI 词]' else word


def after_state(before_item, after, can_compare=True):
    """A rule label identifies a family, never a particular source occurrence."""
    if not can_compare:
        return '不可比较，未检出不代表已解决'
    _, message = before_item
    family = [(w, m) for w, m in after['issues'] if tag_of(m) == tag_of(message)]
    word_key = _word_rule_key(message)
    if word_key:
        if any(_word_rule_key(m) == word_key for _, m in family):
            return '原词项「%s」仍触发该重复词规则；仅词项对应，不证明原位置相同' % word_key[1]
        return ('原词项「%s」未再触发该重复词规则；同类还有 %d 条线索，'
                '不表示字面从全文消失或问题已解决' % (word_key[1], len(family)))
    if not family:
        return '该规则家族未再检出；具体问题仍需核对'
    if any(m == message for _, m in family):
        return '相同规则说明仍出现；未配对原文证据，需核对具体位置'
    return '同标签规则家族仍有 %d 条线索；无法确认这条具体命中' % len(family)


def paragraphs_of(text):
    return [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]


def inline_diff(old, new, mode):
    """字符级对照：删除标红、新增标绿；md 用删除线/粗体，html 用 del/ins。"""
    prefix = 0
    while prefix < min(len(old), len(new)) and old[prefix] == new[prefix]:
        prefix += 1
    suffix = 0
    while (suffix < min(len(old), len(new)) - prefix
           and old[-suffix - 1] == new[-suffix - 1]):
        suffix += 1
    lead = old[:prefix]
    tail = old[len(old) - suffix:] if suffix else ''
    old = old[prefix:len(old) - suffix if suffix else len(old)]
    new = new[prefix:len(new) - suffix if suffix else len(new)]
    # Disable popularity pruning only on a bounded residual; large changes
    # retain SequenceMatcher's protection against quadratic repeated text.
    sm = difflib.SequenceMatcher(None, old, new, autojunk=len(old) * len(new) > 1000000)
    out = [html.escape(lead) if mode == 'html' else lead]
    opcodes = None
    if 0 < abs(len(old) - len(new)) <= 64 and min(len(old), len(new)) > 1000:
        shorter, longer = (old, new) if len(old) < len(new) else (new, old)
        offset = longer.find(shorter)
        if offset >= 0:
            stop = offset + len(shorter)
            if len(old) < len(new):
                opcodes = [('insert', 0, 0, 0, offset),
                           ('equal', 0, len(old), offset, stop),
                           ('insert', len(old), len(old), stop, len(new))]
            else:
                opcodes = [('delete', 0, offset, 0, 0),
                           ('equal', offset, stop, 0, len(new)),
                           ('delete', stop, len(old), len(new), len(new))]
    if len(old) == len(new) and len(old) > 1000:
        different = [i for i, (a, b) in enumerate(zip(old, new)) if a != b]
        if len(different) <= len(old) // 100:
            # Sparse aligned substitutions have exact unchanged anchors even
            # when every character is too popular for SequenceMatcher.
            opcodes, cursor = [], 0
            for i in different:
                if cursor < i:
                    opcodes.append(('equal', cursor, i, cursor, i))
                if opcodes and opcodes[-1][0] == 'replace' and opcodes[-1][2] == i:
                    previous = opcodes.pop()
                    opcodes.append(('replace', previous[1], i + 1, previous[3], i + 1))
                else:
                    opcodes.append(('replace', i, i + 1, i, i + 1))
                cursor = i + 1
    for tag, i1, i2, j1, j2 in (sm.get_opcodes() if opcodes is None else opcodes):
        a, b = old[i1:i2], new[j1:j2]
        if tag == "equal":
            out.append(html.escape(a) if mode == "html" else a)
            continue
        if mode == "html":
            if a:
                out.append('<del>%s</del>' % html.escape(a))
            if b:
                out.append('<ins>%s</ins>' % html.escape(b))
        else:
            if a:
                out.append("~~%s~~" % a)
            if b:
                out.append("**%s**" % b)
    out.append(html.escape(tail) if mode == 'html' else tail)
    return "".join(out)


def _quick_ratio(left, right):
    """Exactly SequenceMatcher.quick_ratio's multiset upper bound, without
    constructing position indexes that only full character diff needs.
    """
    total = len(left) + len(right)
    if not total:
        return 1.0
    common = sum((Counter(left) & Counter(right)).values())
    return 2.0 * common / total


def diff_blocks(before_text, after_text):
    """段落级 opcodes；改写段配对做字符级对照。返回 [(kind, payload)]。"""
    a, b = paragraphs_of(before_text), paragraphs_of(after_text)
    prefix = 0
    while prefix < min(len(a), len(b)) and a[prefix] == b[prefix]:
        prefix += 1
    suffix = 0
    while suffix < min(len(a), len(b)) - prefix and a[-suffix - 1] == b[-suffix - 1]:
        suffix += 1
    a = a[prefix:len(a) - suffix if suffix else len(a)]
    b = b[prefix:len(b) - suffix if suffix else len(b)]
    sm = difflib.SequenceMatcher(None, a, b)
    blocks = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        if tag == "delete":
            blocks.extend(("del", [x]) for x in a[i1:i2])
        elif tag == "insert":
            blocks.extend(("add", [x]) for x in b[j1:j2])
        else:
            n = max(i2 - i1, j2 - j1)
            for k in range(n):
                old = a[i1 + k] if i1 + k < i2 else ""
                new = b[j1 + k] if j1 + k < j2 else ""
                if old and new:
                    if old == new:
                        continue
                    # 相似度过低说明两段本来就不是同一段，硬做字符对照会把整段涂花；
                    # 这种情况退回「删一段 + 增一段」。
                    ratio = _quick_ratio(old, new)
                    if ratio >= 0.5:
                        blocks.append(("mod", (old, new)))
                    else:
                        blocks.append(("del", [old]))
                        blocks.append(("add", [new]))
                elif old:
                    blocks.append(("del", [old]))
                else:
                    blocks.append(("add", [new]))
    return blocks


def change_summary(before_text, after_text, blocks=None):
    if blocks is None:
        blocks = diff_blocks(before_text, after_text)
    return {
        "modified": sum(1 for k, _ in blocks if k == "mod"),
        "added": sum(1 for k, _ in blocks if k == "add"),
        "deleted": sum(1 for k, _ in blocks if k == "del"),
    }


def load_semantic(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    items = data.get("judgments") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError("语义判读 JSON 需要 {\"judgments\": [...]} 或直接给数组")
    out = []
    for item in items:
        if not isinstance(item, dict) or not item.get("candidate"):
            raise ValueError("每条判读至少需要 candidate 字段")
        out.append({
            "candidate": str(item["candidate"]),
            "verdict": str(item.get("verdict", "")),
            "note": str(item.get("note", "")),
        })
    return out


def _candidate_rows(candidates):
    return [m for m in candidates if not m.startswith('[语义候选] 以上候选')]


def _candidate_targets(candidate, candidates):
    value = candidate.strip()
    if not value or value in ('[语义候选]', '语义候选'):
        return []
    exact = [m for m in _candidate_rows(candidates) if m.strip() == value]
    return exact or [m for m in _candidate_rows(candidates) if value in m]


def _verdict_for(message, semantic, candidates):
    """Exact full rows win; historical names/fragments must uniquely resolve.

    Generic labels, many-to-many matches, duplicates and disclaimers stay unpaired.
    """
    if message not in _candidate_rows(candidates) or candidates.count(message) != 1:
        return None
    exact = [item for item in semantic or () if item['candidate'].strip() == message.strip()]
    if exact:
        return exact[0] if len(exact) == 1 else None
    matches = [item for item in semantic or () if _candidate_targets(item['candidate'], candidates) == [message]]
    return matches[0] if len(matches) == 1 else None


def _unpaired_reason(message, semantic, candidates):
    if message.startswith('[语义候选] 以上候选'):
        return '说明行不挂靠判读'
    if candidates.count(message) != 1:
        return '候选行重复，无法唯一定位'
    if sum(item['candidate'].strip() == message.strip() for item in semantic or ()) > 1:
        return '同一完整候选有多条判读'
    return '未提供该项的唯一判读，或短名称/片段过宽、重复；请核对上表'


def _md_cell(text):
    return text.replace("|", "\\|")


def protected_result(before_text, after_text):
    """相似度低时仍做比对，只标注“可能无关”，避免大量删改恰好绕过检查。"""
    ratio = _quick_ratio(before_text, after_text)
    result = guard.compare(before_text, after_text)
    result["ratio"] = ratio
    result["possibly_unrelated"] = ratio < 0.3
    return result


def protected_lead(result):
    summary = result["summary"]
    if not result["hard"] and not result["soft"]:
        lead = "受保护内容：未发现丢失或结构改变。"
    else:
        lead = ("受保护内容：丢失/改变 %d 项、观察 %d 项、新增 %d 项；逐条见下。"
                % (summary["hard"], summary["soft"], summary["added"]))
    if result.get("possibly_unrelated"):
        lead += ("两稿相似度仅 %.2f，可能不是同一篇的修订；以下差异仍需人工确认，"
                 "不能直接当作误删。" % result["ratio"])
    return lead


def _version_rows(before_text, before, drafts, genre, language):
    """One common baseline. No score-based ranking or shared verdicts."""
    rows = []
    for number, (name, text, stats, protected) in enumerate(drafts, 1):
        if stats is None:
            stats = profile(text, genre, language)
            protected = protected_result(before_text, text)
        summary = protected["summary"]
        score = str(stats["score"]) if comparable(before, stats) else "不比较"
        flags = list(dict.fromkeys(item["kind"] for item in protected["soft"]))
        if protected["possibly_unrelated"]:
            flags.append("相似度低")
        rows.append((str(number), name, score, str(summary["hard"]),
                     str(summary["soft"]), "、".join(flags) or "—"))
    return rows


VERSION_HEADERS = ("版本", "文件", "静态分", "结构改变", "观察数", "复核线索")
VERSION_NOTE = ("各版均与同一原稿比较，按输入顺序列出。先核对事实、条件和作者声音，再看表达收益。"
                "下方逐段对照与人工判读只对应版本 1。")


def _md_literal(value):
    return re.sub(r"([\\`*_{}\[\]()#|~])", r"\\\1",
                  html.escape(" ".join(value.splitlines()), quote=False))


def build_md(before_text, after_text, before, after, name0, name1, semantic, title, versions=None, protected=None):
    parts = []
    parts.append("# %s" % title)
    parts.append("")
    parts.append("改前 `%s` → 改后 `%s`。分数口径与 ai_smell_lint 规则集 %s 一致："
                 "只表示本规则集加权命中，不判作者身份、文学质量或外部检测结果；"
                 "分数下降不等于改稿一定变好，须按条目核读。"
                 % (name0, name1, lint.RULESET_VERSION))
    parts.append("")
    parts.append("**结论**：" + conclusion(before, after))
    parts.append("")

    if versions:
        parts.extend(["## 多稿对照", "", VERSION_NOTE, "",
                      "| " + " | ".join(VERSION_HEADERS) + " |",
                      "| " + " | ".join(["---"] * len(VERSION_HEADERS)) + " |"])
        for row in versions:
            parts.append("| " + " | ".join(map(_md_literal, row)) + " |")
        parts.append("")
    parts.append("## 一、指标前后对比")
    parts.append("")
    parts.append("| 指标 | 改前 | 改后 | 变化 |")
    parts.append("| --- | ---: | ---: | --- |")
    for label, old, new, delta, digits in metric_rows(before, after):
        change = metric_change(delta, digits)
        parts.append("| %s | %s | %s | %s |" % (label, _num(old, digits), _num(new, digits), change))
    parts.append("")

    parts.append("## 二、改前命中分级清单")
    parts.append("")
    parts.append("### 加权项（需逐条核读）")
    parts.append("")
    if before["weighted"]:
        for w, m in sorted(before["weighted"], key=lambda x: -x[0]):
            parts.append("- **%d** %s（改后：%s）" % (w, m, after_state((w, m), after, comparable(before, after))))
    else:
        parts.append("- " + ("无加权命中。" if comparable(before, after) else "当前范围不可比较；未检出不表示无问题。"))
    parts.append("")
    parts.append("### 零权重观察（只标位置，不作改写依据）")
    parts.append("")
    if before["observed"]:
        for _, m in before["observed"]:
            parts.append("- %s" % m)
    else:
        parts.append("- 无观察行。")
    parts.append("")

    blocks = diff_blocks(before_text, after_text)
    summary = change_summary(before_text, after_text, blocks=blocks)
    parts.append("## 三、逐段对照")
    parts.append("")
    parts.append("~~删除线~~ 为改前文字，**粗体** 为改后文字；未改动段落已省略。"
                 "改写 %d 段、新增 %d 段、删除 %d 段。"
                 % (summary["modified"], summary["added"], summary["deleted"]))
    parts.append("")
    if not blocks:
        parts.append("两稿逐段一致（可能只改了标点或空行）。")
    for kind, payload in blocks:
        if kind == "mod":
            parts.append("> %s" % inline_diff(payload[0], payload[1], "md"))
        elif kind == "del":
            parts.append("> ~~%s~~" % payload[0])
        else:
            parts.append("> **%s**" % payload[0])
        parts.append("")
    parts.append("")

    parts.append("## 四、语义候选与人工判读")
    parts.append("")
    candidates = [m for _, m in after["observed"] if tag_of(m) == "[语义候选]"]
    if semantic:
        parts.append("| 候选 | 判读 | 说明 |")
        parts.append("| --- | --- | --- |")
        for item in semantic:
            parts.append("| %s | %s | %s |" % (_md_cell(item["candidate"]),
                                               _md_cell(item["verdict"]),
                                               _md_cell(item["note"])))
        parts.append("")
    if candidates:
        parts.append("改后稿的语义候选（需要逐条答是/否；候选存在不等于有问题）：")
        parts.append("判读优先按完整候选行匹配；短名称/片段仅在双方唯一对应时挂靠，通用标签或重复/歧义条目不自动配对，原始判读保留在上表。")
        parts.append("")
        for m in candidates:
            hit = _verdict_for(m, semantic, candidates)
            mark = (" → 判读：%s" % hit["verdict"]) if hit else (
                " → 未挂靠：" + _unpaired_reason(m, semantic, candidates) if semantic else "")
            parts.append("- %s%s" % (m, mark))
    else:
        parts.append("改后稿没有语义候选行；语义候选只在命中时输出（ai_smell_lint.py --candidates）。")
    parts.append("")

    parts.append("## 五、受保护内容核对")
    parts.append("")
    if protected is None:
        protected = protected_result(before_text, after_text)
    parts.append(protected_lead(protected))
    parts.append("")
    if protected["hard"]:
        parts.append("| 类型 | 位置（改前） | 说明 |")
        parts.append("| --- | ---: | --- |")
        for item in protected["hard"]:
            parts.append("| %s | %s | %s |" % (
                _md_cell(item["kind"]),
                item.get("line_before", "-"),
                _md_cell(item["detail"])))
        parts.append("")
    if protected["soft"]:
        parts.append("观察项（不阻断，需人工判断是否为有意改写）：")
        parts.append("")
        for item in protected["soft"]:
            parts.append("- %s %s" % (item["kind"], _md_literal(guard.observation_text(item))))
        parts.append("")
    parts.append("机械比对只覆盖可识别结构与部分用词，不等于事实核读；新增内容不在此判定。")
    parts.append("")
    return "\n".join(parts)


HTML_CSS = """
body{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;
max-width:980px;margin:32px auto;padding:0 20px;line-height:1.75;color:#1f2328}
h1{font-size:24px;border-bottom:2px solid #d0d7de;padding-bottom:8px}
h2{font-size:19px;margin-top:32px;border-bottom:1px solid #eaecef;padding-bottom:4px}
h3{font-size:16px;color:#57606a}
table{border-collapse:collapse;width:100%;margin:12px 0}
th,td{border:1px solid #d0d7de;padding:6px 10px;text-align:left;font-size:14px}
th{background:#f6f8fa}
td:not(:first-child){font-variant-numeric:tabular-nums}
del{background:#ffecec;color:#b42318;text-decoration:line-through}
ins{background:#e8f5ec;color:#0b6b35;text-decoration:none;font-weight:600}
blockquote{margin:8px 0;padding:6px 12px;border-left:3px solid #d0d7de;color:#24292f}
.small{color:#57606a;font-size:13px}
"""


def build_html(before_text, after_text, before, after, name0, name1, semantic, title, versions=None, protected=None):
    e = html.escape
    out = []
    out.append("<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">")
    out.append("<title>%s</title><style>%s</style></head><body>" % (e(title), HTML_CSS))
    out.append("<h1>%s</h1>" % e(title))
    out.append('<p class="small">改前 <code>%s</code> → 改后 <code>%s</code>。'
               '分数口径与 ai_smell_lint 规则集 %s 一致：只表示加权命中，'
               '不判作者身份、文学质量或外部检测结果。</p>'
               % (e(name0), e(name1), e(lint.RULESET_VERSION)))
    out.append("<p><strong>结论</strong>：%s</p>" % e(conclusion(before, after)))

    if versions:
        out.append("<h2>多稿对照</h2><p>%s</p><table><tr>" % e(VERSION_NOTE))
        out.extend("<th>%s</th>" % e(value) for value in VERSION_HEADERS)
        out.append("</tr>")
        for row in versions:
            out.append("<tr>" + "".join("<td>%s</td>" % e(value) for value in row) + "</tr>")
        out.append("</table>")
    out.append("<h2>一、指标前后对比</h2><table><tr><th>指标</th><th>改前</th><th>改后</th><th>变化</th></tr>")
    for label, old, new, delta, digits in metric_rows(before, after):
        change = metric_change(delta, digits)
        out.append("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
                   % (e(label), _num(old, digits), _num(new, digits), e(change)))
    out.append("</table>")

    out.append("<h2>二、改前命中分级清单</h2><h3>加权项（需逐条核读）</h3><ul>")
    if before["weighted"]:
        for w, m in sorted(before["weighted"], key=lambda x: -x[0]):
            out.append("<li><strong>%d</strong> %s（改后：%s）</li>"
                       % (w, e(m), e(after_state((w, m), after, comparable(before, after)))))
    else:
        out.append("<li>%s</li>" % ("无加权命中。" if comparable(before, after) else "当前范围不可比较；未检出不表示无问题。"))
    out.append("</ul><h3>零权重观察（只标位置，不作改写依据）</h3><ul>")
    if before["observed"]:
        for _, m in before["observed"]:
            out.append("<li>%s</li>" % e(m))
    else:
        out.append("<li>无观察行。</li>")
    out.append("</ul>")

    blocks = diff_blocks(before_text, after_text)
    summary = change_summary(before_text, after_text, blocks=blocks)
    out.append("<h2>三、逐段对照</h2>")
    out.append('<p class="small"><del>红底删除</del> 为改前文字，<ins>绿底</ins> 为改后文字；'
               "未改动段落已省略。改写 %d 段、新增 %d 段、删除 %d 段。</p>"
               % (summary["modified"], summary["added"], summary["deleted"]))
    if not blocks:
        out.append("<p>两稿逐段一致（可能只改了标点或空行）。</p>")
    for kind, payload in blocks:
        if kind == "mod":
            body = inline_diff(payload[0], payload[1], "html")
        elif kind == "del":
            body = "<del>%s</del>" % e(payload[0])
        else:
            body = "<ins>%s</ins>" % e(payload[0])
        out.append("<blockquote>%s</blockquote>" % body)

    out.append("<h2>四、语义候选与人工判读</h2>")
    candidates = [m for _, m in after["observed"] if tag_of(m) == "[语义候选]"]
    if semantic:
        out.append("<table><tr><th>候选</th><th>判读</th><th>说明</th></tr>")
        for item in semantic:
            out.append("<tr><td>%s</td><td>%s</td><td>%s</td></tr>"
                       % (e(item["candidate"]), e(item["verdict"]), e(item["note"])))
        out.append("</table>")
    if candidates:
        out.append("<p>改后稿的语义候选（需要逐条答是/否；候选存在不等于有问题）：</p>"
                   "<p>判读优先按完整候选行匹配；短名称/片段仅在双方唯一对应时挂靠，通用标签或重复/歧义条目不自动配对，原始判读保留在上表。</p><ul>")
        for m in candidates:
            hit = _verdict_for(m, semantic, candidates)
            mark = (" → 判读：%s" % e(hit["verdict"])) if hit else (
                " → 未挂靠：" + e(_unpaired_reason(m, semantic, candidates)) if semantic else "")
            out.append("<li>%s%s</li>" % (e(m), mark))
        out.append("</ul>")
    else:
        out.append("<p>改后稿没有语义候选行。</p>")

    out.append("<h2>五、受保护内容核对</h2>")
    if protected is None:
        protected = protected_result(before_text, after_text)
    out.append("<p>%s</p>" % e(protected_lead(protected)))
    if protected["hard"]:
        out.append("<table><tr><th>类型</th><th>位置（改前）</th><th>说明</th></tr>")
        for item in protected["hard"]:
            out.append("<tr><td>%s</td><td>%s</td><td>%s</td></tr>" % (
                e(item["kind"]),
                e(str(item.get("line_before", "-"))),
                e(item["detail"])))
        out.append("</table>")
    if protected["soft"]:
        out.append("<p>观察项（不阻断，需人工判断是否为有意改写）：</p><ul>")
        for item in protected["soft"]:
            out.append("<li>%s %s</li>" % (e(item["kind"]), e(guard.observation_text(item))))
        out.append("</ul>")
    out.append('<p class="small">机械比对只覆盖可识别结构与部分用词，不等于事实核读；'
               "新增内容不在此判定。</p>")
    out.append("</body></html>")
    return "\n".join(out)


def read(path):
    # 与 ai_smell_lint 共用解码顺序（UTF-8 / GBK / UTF-16 与 UTF-32 BOM），
    # 避免同一稿能 lint 却在对比报告里报“无法读取”。
    return lint.read_text(str(path))


def _output_target(out, inputs):
    """Resolve links using native path semantics; existing input hardlinks also
    count as the same file. Metadata failures must not silently allow writing.
    """
    target = Path(out).resolve()
    try:
        info = target.stat()
    except FileNotFoundError:
        info = None
    for value in inputs:
        source = Path(value).resolve()
        source_info = source.stat()
        if target == source or (info is not None and os.path.samestat(info, source_info)):
            raise ValueError('报告输出不能覆盖输入稿件或语义判读文件（含路径别名和硬链接）：%s' % out)
    if info is not None:
        if not stat.S_ISREG(info.st_mode):
            raise OSError('报告输出必须是普通文件：%s' % out)
        if not info.st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH):
            raise PermissionError('报告输出文件为只读：%s' % out)
        # Unlike rename, this respects actual write access/ACLs of an existing
        # file. Opening without O_TRUNC does not change its content.
        fd = os.open(str(target), os.O_WRONLY)
        os.close(fd)
    identity = ((info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_mode)
                if info is not None else None)
    return target, info, identity


def _copy_windows_dacl(source, target):
    """Apply an existing report's DACL before any manuscript text is staged."""
    import ctypes
    from ctypes import wintypes as W
    adv = ctypes.WinDLL('advapi32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    ptr = ctypes.c_void_p
    adv.GetNamedSecurityInfoW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD,
        ctypes.POINTER(ptr), ctypes.POINTER(ptr), ctypes.POINTER(ptr), ctypes.POINTER(ptr), ctypes.POINTER(ptr)]
    adv.GetNamedSecurityInfoW.restype = W.DWORD
    adv.SetNamedSecurityInfoW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, ptr, ptr, ptr, ptr]
    adv.SetNamedSecurityInfoW.restype = W.DWORD
    adv.GetSecurityDescriptorControl.argtypes = [ptr, ctypes.POINTER(W.WORD), ctypes.POINTER(W.DWORD)]
    adv.GetSecurityDescriptorControl.restype = W.BOOL
    kernel.LocalFree.argtypes = [ptr]
    kernel.LocalFree.restype = ptr
    descriptor, dacl = ptr(), ptr()
    code = adv.GetNamedSecurityInfoW(str(source), 1, 4, None, None, ctypes.byref(dacl), None, ctypes.byref(descriptor))
    if code:
        raise ctypes.WinError(code)
    try:
        control, revision = W.WORD(), W.DWORD()
        if not adv.GetSecurityDescriptorControl(descriptor, ctypes.byref(control), ctypes.byref(revision)):
            raise ctypes.WinError(ctypes.get_last_error())
        protection = 0x80000000 if control.value & 0x1000 else 0x20000000
        code = adv.SetNamedSecurityInfoW(str(target), 1, 4 | protection, None, None, dacl, None)
        if code:
            raise ctypes.WinError(code)
    finally:
        kernel.LocalFree(descriptor)


def _replace_report(temp, target, existing):
    if os.name != 'nt' or not existing:
        os.replace(str(temp), str(target))
        return
    # ReplaceFileW preserves the existing Windows DACL and supported metadata.
    # Do not use REPLACEFILE_IGNORE_MERGE_ERRORS/IGNORE_ACL_ERRORS. A same-directory
    # backup also keeps the old bytes recoverable if the native operation fails.
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    replace = kernel.ReplaceFileW
    replace.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR,
                        wintypes.DWORD, wintypes.LPVOID, wintypes.LPVOID]
    replace.restype = wintypes.BOOL
    backup = target.parent / ('.humanize-report-backup-' + uuid.uuid4().hex + '.tmp')
    if backup.exists():
        raise FileExistsError('报告备份名称已存在，未替换')
    if not replace(str(target), str(temp), str(backup), 0, None, None):
        error = ctypes.WinError(ctypes.get_last_error())
        if backup.exists():
            try:
                os.replace(str(backup), str(target))
            except OSError as restore_error:
                raise OSError('旧报告保存在 %s；自动恢复失败：%s；原错误：%s'
                              % (backup, restore_error, error)) from error
        raise error
    try:
        backup.unlink()
    except OSError as exc:
        print('报告已写入，但旧报告备份未清理 %s：%s' % (backup, exc), file=sys.stderr)


def write_report(out, page, inputs, prepared=None):
    """Stage alongside the resolved report, then replace only after a complete
    write. A symlink stays a symlink; independent hardlink aliases keep old bytes.
    """
    target, info, identity = prepared if prepared is not None else _output_target(out, inputs)
    temp = None
    try:
        current, _, current_identity = _output_target(out, inputs)
        if current != target or current_identity != identity:
            raise OSError('输出路径或已有报告在生成期间发生变化；未替换，请核对后重试')
        # Exclusive creation with 0666 respects the process umask for new reports,
        # unlike NamedTemporaryFile's fixed owner-only mode. Own only a file whose
        # creation succeeded; never clean up a preexisting name on collision.
        candidate = target.parent / ('.humanize-report-' + uuid.uuid4().hex + '.tmp')
        mode = 0o600 if info is not None and os.name != 'nt' else 0o666
        fd = os.open(str(candidate), os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
        temp = candidate
        try:
            stream = os.fdopen(fd, 'w', encoding='utf-8')
        except BaseException:
            os.close(fd)
            raise
        with stream:
            if info is not None:
                if os.name == 'nt':
                    _copy_windows_dacl(target, temp)
                else:
                    shutil.copystat(str(target), str(temp))
            stream.write(page)
            stream.flush()
            os.fsync(stream.fileno())
        current, _, current_identity = _output_target(out, inputs)
        if current != target or current_identity != identity:
            raise OSError('输出路径或已有报告在生成期间发生变化；未替换，请核对后重试')
        _replace_report(temp, target, info is not None)
        temp = None
    finally:
        if temp is not None:
            try:
                temp.unlink()
            except FileNotFoundError:
                pass
            except OSError as exc:
                print('无法清理报告暂存文件 %s：%s' % (temp, exc), file=sys.stderr)


def main(argv=None):
    ap = argparse.ArgumentParser(description="改前/改后对比报告")
    ap.add_argument("before", help="改前文本")
    ap.add_argument("after", help="改后文本")
    ap.add_argument("--genre", default="general", help="文体：%s" % "/".join(lint.GENRES))
    ap.add_argument("--language", default="auto", help="auto/zh/en/mixed")
    ap.add_argument("--format", choices=("md", "html"), default="md")
    ap.add_argument("--out", help="输出路径；不可覆盖任一输入（含别名）；默认 %s.md/.html" % DEFAULT_OUT)
    ap.add_argument("--variant", action="append", default=[], metavar="FILE",
                    help="追加修订稿到多稿对照，可重复；详细对照和语义判读仅针对第一稿")
    ap.add_argument("--semantic", help="人工判读 JSON：{\"judgments\": [{\"candidate\":…}]}")
    ap.add_argument("--title", default="改前改后对比报告")
    args = ap.parse_args(argv)

    if args.genre not in lint.GENRES:
        print("未知 --genre: %s（可选: %s）" % (args.genre, "/".join(lint.GENRES)), file=sys.stderr)
        return 2
    if args.language not in lint.LANGUAGES:
        print("未知 --language: %s（可选: %s）"
              % (args.language, "/".join(lint.LANGUAGES)), file=sys.stderr)
        return 2
    try:
        before_text, after_text = read(args.before), read(args.after)
    except (OSError, UnicodeError) as exc:
        print("无法读取输入: %s" % exc, file=sys.stderr)
        return 2
    try:
        semantic = load_semantic(args.semantic) if args.semantic else None
    except (OSError, ValueError) as exc:
        print("无法读取语义判读 JSON: %s" % exc, file=sys.stderr)
        return 2

    out = args.out or ("%s.%s" % (DEFAULT_OUT, args.format))
    inputs = [args.before, args.after] + args.variant + ([args.semantic] if args.semantic else [])
    try:
        prepared = _output_target(out, inputs)
    except (OSError, ValueError, RuntimeError) as exc:
        print('无法准备报告输出：%s' % exc, file=sys.stderr)
        return 2

    before = profile(before_text, args.genre, args.language)
    after = profile(after_text, args.genre, args.language)
    versions = protected = None
    if args.variant:
        protected = protected_result(before_text, after_text)

        def drafts():
            yield args.after, after_text, after, protected
            for path in args.variant:
                yield path, read(path), None, None

        try:
            versions = _version_rows(before_text, before, drafts(), args.genre, args.language)
        except (OSError, UnicodeError) as exc:
            print("无法读取追加稿: %s" % exc, file=sys.stderr)
            return 2
    render = build_html if args.format == "html" else build_md
    page = render(before_text, after_text, before, after, args.before, args.after,
                  semantic, args.title, versions, protected)
    try:
        write_report(out, page, inputs, prepared=prepared)
    except (OSError, ValueError, RuntimeError) as exc:
        print('无法写入报告：%s' % exc, file=sys.stderr)
        return 2
    print("报告 → %s\n%s" % (out, conclusion(before, after)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
