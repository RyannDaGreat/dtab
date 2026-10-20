"""
Tests for dtab. Run with no arguments from the repo root:

    python test/test_dtab.py

Checks:
  1. dtab.py doctests.
  2. dtab.py and dtab.js agree with the ORIGINAL Lab-In-A-Cube djson.js (vendored untouched in
     test/original/, run under node by test/run_original.js with its raw-string leaf option) on every
     sample except those in DEVIATING.
  3. dtab.py and dtab.js agree with each other on every sample; the deviating samples match their goldens
     in test/expected/, which were diffed against the original when written. The differences are exactly:
     blank lines are ignored, comma keys respect line order (in game_config
     that is one leaf, deltas.initial.l1.intensity, where the original ignored the later `l1	intensity 1`),
     multiline strings (`key word` with lines under it, including inline paths), ignored trailing tabs,
     whitespace after a comma in a key (comma_whitespace.dtab), and anonymous list entries (lists.dtab).
     String/container replacements and mixed named/anonymous keys are errors.
  4. parse(stringify(parse(text))) == parse(text) for every sample.
  5. The key rule (letters, digits, _ . - / ?): bad keys are rejected with a line number in parse and in
     stringify, and the Python and JS character classes agree on a set of Unicode probes. Whitespace after
     a comma in a key (`a, b`, `a,` continued on the next line): both parsers give the same tree or error.
  6. node test/test_dtab.js.
  7. Vim: the syntax groups over test/samples/highlight.dtab match test/expected/highlight.txt byte by byte
     (that sample deliberately contains invalid keys, so it is not parsed), embedded languages (only those a
     file uses, and a language an edit adds comes in) and the tabs
     that start a string's line, lines of a few thousand characters without E363 or a slow regex engine,
     reading bottom-up costing about what reading top-down does (no match runs past its line), the Tab and shift keys, J, :DtabPreview, and plugin/dtab.vim sets the
     filetype when the repo is on 'runtimepath', which is what Vundle and vim-plug do.
  8. docs/index.html in headless Chrome (test/test_web.js), skipped with a message if puppeteer is not
     installed (`npm install --no-save puppeteer && npx puppeteer browsers install chrome`).
  9. The VS Code extension's TextMate grammar tokenizes the vim highlight sample the same way vim does,
     and its indentation and preview logic (test/test_vscode.js), skipped if vscode-textmate is not installed
     (`npm install --no-save vscode-textmate vscode-oniguruma`).
 10. The JSON preview inside the installed VS Code, in an isolated profile (test/test_vscode_live.js),
     skipped if @vscode/test-electron is not installed.
 11. The comment toggle: dtab.py, dtab.js and dtab.vim (through gc and gcc as typed, and its pure function
     directly) on the hand-written cases of test/comment_cases.json and on thousands of random documents and
     selections: they agree, toggling twice gives the text back, only spaces at entry starts change, and
     commenting every line of any document parses to {}. The demo and VS Code run the same cases.
 12. The agent skill: every ```dtab fence in skills/dtab/SKILL.md parses, in Python and in JS, to the
     ```json fence right after it, which also proves the fences hold real tabs.

Needs: python 3, node, vim. The optional packages go in together, since an `npm install --no-save` removes
the ones it was not given: `npm install --no-save puppeteer vscode-textmate vscode-oniguruma @vscode/test-electron`.
"""

import doctest
import json
import math
import random
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "dtab" / "SKILL.md"
HIGHLIGHT_SAMPLE = ROOT / "test" / "samples" / "highlight.dtab"
SAMPLES = sorted(path for path in (ROOT / "test" / "samples").glob("*.dtab") if path != HIGHLIGHT_SAMPLE)
DEVIATING = {"deviations.dtab", "game_config.dtab", "multiline.dtab", "comma_whitespace.dtab", "edge_cases.dtab", "path_blocks.dtab", "lists.dtab"}  # multiline strings, ignored trailing tabs and whitespace after commas differ from the original
COMMENT_CASES = json.loads((ROOT / "test" / "comment_cases.json").read_text())["cases"]   # hand-written, shared by every editor's test
COMMENT_ALPHABET = ["a", "b", " ", " ", "\t", "\t", ",", "\u00e9", "\U0001F600", "\u00a0"]   # what the entry scanner weighs, multibyte and a non-breaking space included
RANDOM_COMMENT_CASES = 3000   # random documents and selections the toggle properties are checked on
RANDOM_VIM_COMMENT_CASES = 400   # of those, one selection each, run through vim's gestures
VIM_MAXCOL = 2 ** 31 - 1   # vim's v:maxcol: a selection to the line's end
IDENTIFIER_PROBES = ["café", "变量", "x²", "_x", "0x", "a-b", "ok_1", "ª", "Ⅻ", "℘", "ℕ", "𝔸", "a.b", "é1", "1é", "a/b", "a:b", "ä-ö.ü", "١٢٣", "a~b"]   # the key rule, py vs js

sys.path.insert(0, str(ROOT))
import dtab  # noqa: E402


def run(*command):
    """Query (runs a subprocess). The command's stdout."""
    return subprocess.run(command, capture_output=True, text=True, check=True, cwd=ROOT).stdout


def raises_value_error(function, *fragments):
    """Query (calls function). Asserts function() raises ValueError mentioning every fragment."""
    try:
        function()
    except ValueError as error:
        for fragment in fragments:
            assert fragment in str(error), "error %r does not mention %r" % (str(error), fragment)
        return
    raise AssertionError("expected a ValueError mentioning %r" % (fragments,))


def fenced_pairs(markdown):
    """
    Pure function. The (dtab, json) text of every ```dtab fence that a ```json fence follows directly.

    Examples:
        >>> fenced_pairs('Rules.\\n```dtab\\na\\tb 1\\n```\\n```json\\n{"a": {"b": "1"}}\\n```\\n```dtab\\nunpaired 1\\n```\\n')
        [('a\\tb 1', '{"a": {"b": "1"}}')]
    """
    return re.findall(r"^```dtab\n(.*?)\n```\n```json\n(.*?)\n```$", markdown, re.DOTALL | re.MULTILINE)


def test_doctests():
    failed, _ = doctest.testmod(dtab)
    assert failed == 0, "dtab.py doctests failed"
    failed, _ = doctest.testmod(sys.modules[__name__])
    assert failed == 0, "test helper doctests failed"


def test_skill_examples():
    """Every dtab example in skills/dtab/SKILL.md gives the JSON after it, in Python and in JS."""
    pairs = fenced_pairs(SKILL.read_text())
    assert len(pairs) >= 4, "SKILL.md should teach by dtab/json example pairs, found %d" % len(pairs)
    with tempfile.TemporaryDirectory() as directory:
        for number, (text, expected_json) in enumerate(pairs, 1):
            expected = json.loads(expected_json)
            assert dtab.parse(text) == expected, "SKILL.md example %d: dtab.py gives %r" % (number, dtab.parse(text))
            sample = Path(directory) / ("example_%d.dtab" % number)
            sample.write_text(text)
            js_tree = json.loads(run("node", "dtab.js", str(sample)))
            assert js_tree == expected, "SKILL.md example %d: dtab.js gives %r" % (number, js_tree)


def test_readers_agree():
    for path in SAMPLES:
        python_tree = dtab.parse(path.read_text())
        js_tree = json.loads(run("node", "dtab.js", str(path)))
        assert python_tree == js_tree, "%s: dtab.py and dtab.js disagree" % path.name
        if path.name in DEVIATING:
            golden = json.loads((ROOT / "test" / "expected" / (path.stem + ".json")).read_text())
            assert python_tree == golden, "%s: does not match golden" % path.name
        else:
            original = json.loads(run("node", "test/run_original.js", str(path)))
            assert python_tree == original, "%s: does not match the original djson.js" % path.name


def test_round_trips():
    for path in SAMPLES:
        once = dtab.parse(path.read_text())
        assert dtab.parse(dtab.stringify(once)) == once, "%s: did not round trip" % path.name


def test_key_rule():
    for text, fragments in [
        ("a\tc|d 1", ["line 1", "'c|d'"]),
        ("ok\n\tk:v 2", ["line 2", "'k:v'"]),
        ("~scope\n\tx 1", ["'~scope'"]),
        ("log\t@ e", ["'@'"]),
        ("a,b#c\tx 1", ["'a,b#c'"]),
        ("\"quoted\" 1", ["'\"quoted\"'"]),
    ]:
        raises_value_error(lambda: dtab.parse(text), *fragments)
    assert dtab.parse("a sql\nb 1\nc \n\tline\n\t\ttabbed\nd any tag at all\n\ttext") == {"a": "sql", "b": "1", "c": "line\n\ttabbed", "d": "text"}, "a leaf is a leaf until lines follow; then its text is the tag and the lines, verbatim past one tab, the value"
    assert dtab.parse("123aa 1\nfile.json 2\nfile-thing.json 3\n123.json-yaml 4\nitems 5\n_p 6\ncafé 7\n-x 8\nassets/logo.png 9\n/ 10\nready? 11\n? 12") == {
        "123aa": "1", "file.json": "2", "file-thing.json": "3", "123.json-yaml": "4", "items": "5", "_p": "6", "café": "7", "-x": "8", "assets/logo.png": "9", "/": "10", "ready?": "11", "?": "12"}
    for tree in [{"a b": "1"}, {"a,b": "1"}, {"a|b": "1"}, {"": "1"}, {",": "1"}]:
        raises_value_error(lambda: dtab.stringify(tree), "dtab")
    for tree in [[], {"a": []}, [[]]]:
        raises_value_error(lambda: dtab.stringify(tree), "empty lists have no representation")
    assert dtab.parse(dtab.stringify({0: "a", "file.json": "b"})) == {"0": "a", "file.json": "b"}   # int keys are written as text
    for value in ["x\ny", "x\ty", "a\n\n\tb\n  c", "#!/bin/bash\necho hi", ""]:
        assert dtab.parse(dtab.stringify({"a": value})) == {"a": value}, "multiline round trip failed for %r" % value
    def accepted(probe):
        try:
            dtab.parse(probe + " 1")
            return True
        except ValueError:
            return False
    python_verdicts = [accepted(probe) for probe in IDENTIFIER_PROBES]
    js_verdicts = json.loads(run(
        "node", "-e",
        "const d = require('./dtab.js'); console.log(JSON.stringify(%s.map(p => { try { d.parse(p + ' 1'); return true } catch { return false } })))"
        % json.dumps(IDENTIFIER_PROBES),
    ))
    assert python_verdicts == js_verdicts, "identifier rule differs: %s" % [
        (probe, py, js) for probe, py, js in zip(IDENTIFIER_PROBES, python_verdicts, js_verdicts) if py != js]


COMMA_CASES = {   # text -> the tree, or the fragment of the error; the same in Python and in JS
    "a, b 1": {"a": "1", "b": "1"},
    "a,\tb 1": {"a": "1", "b": "1"},
    "a,\nb 1": {"a": "1", "b": "1"},
    "a,\n\tb 1": {"a": "1", "b": "1"},
    "a,\n\n\n\tb 1": {"a": "1", "b": "1"},
    "a, \tb 1": {"a": "1", "b": "1"},
    "a,\t\n\tb 1": {"a": "1", "b": "1"},
    "a, b, c 1": {"a": "1", "b": "1", "c": "1"},
    "a,\n\tb,\n\tc 1": {"a": "1", "b": "1", "c": "1"},
    "\ta,\n\t\tb 1": {"a": "1", "b": "1"},
    "servers\talpha,\n\tbeta\tport 80": {"servers": {"alpha": {"port": "80"}, "beta": {"port": "80"}}},
    "a,\n\tb\n\t\tc 1": {"a": {"c": "1"}, "b": {"c": "1"}},   # the logical line keeps the first line's indent
    "q,\n\tr sql\n\tSELECT 1\nafter 2": {"q": "SELECT 1", "r": "SELECT 1", "after": "2"},   # a split header
    "items txt\n\tapple,\n\tbanana\nafter 1": {"items": "apple,\nbanana", "after": "1"},   # text is verbatim
    "x a, b\ty c,": {"x": "a, b", "y": "c,"},   # values keep their commas and spaces
    "a,": "line 1: invalid key 'a,': a comma needs a key",
    "a,\n comment\nb 1": "line 1: invalid key 'a,'",
    "a,\n\t comment\nb 1": "line 1: invalid key 'a,'",
    "a,\t b 1": "line 1: invalid key 'a,'",
    "a,\n  b 1": "line 1: invalid key 'a,'",   # spaces after a line break are a comment, not indentation
    ",a 1": "invalid key ',a'",
    "a,,b 1": "invalid key 'a,,b'",
    "a, ,b 1": "invalid key 'a,,b'",
    "a,\nb|c 1": "line 1: invalid key 'a,b|c': keys may contain",
    "a,\n\tb x\ty 2\n\tz 3": {"a": "x", "b": "x", "y": "z 3"},
    ", red\n, blue": ["red", "blue"],
    ", red\t, blue\t, red": ["red", "blue", "red"],
    ", hello, world": ["hello, world"],
    ",": [{}],
    ", ": [""],
    ",\n,": [{}, {}],
    ",\t\t\n, last": [{}, "last"],
    ",\t, 1\t, 2\n,\t, 3\t, 4": [["1", "2"], ["3", "4"]],
    ",\n\t,\n\t\t, 1\n,\n\t,\n\t\t, 2": [[["1"]], [["2"]]],
    "items\t, red\nitems\t, blue": {"items": ["red", "blue"]},
    "a,b\t, x\nb\t, y": {"a": ["x"], "b": ["x", "y"]},
    "a,a\t, x": {"a": ["x"]},
    "a,\n\tb\t, x": {"a": ["x"], "b": ["x"]},
    ",\tname Ada\tage 36\n,\tname Bea": [{"name": "Ada", "age": "36"}, {"name": "Bea"}],
    ", txt\n\tline one\n\tline\ttwo\n, last": ["line one\nline\ttwo", "last"],
    ", \n\t, literal": [", literal"],
    ",\n\tname Ada\n\tname Grace\n, end": [{"name": "Grace"}, "end"],
    "empty\nitems\t,": {"empty": {}, "items": [{}]},
    "__proto__\t, x\nconstructor\t, y\ntoString z": {"__proto__": ["x"], "constructor": ["y"], "toString": "z"},
    "bluej_insert_binary_random_code x": {"bluej_insert_binary_random_code": "x"},
    ", 1\nkey 2": "line 2: cannot mix list entries and named keys",
    "key 1\n, 2": "line 2: cannot mix list entries and named keys",
    "a\t, 1\na\tkey 2": "line 2: cannot mix list entries and named keys",
    "a\tkey 1\na\t, 2": "line 2: cannot mix list entries and named keys",
    "a\t,\na\tkey": "line 2: cannot mix list entries and named keys",
    "a\tkey\na\t,": "line 2: cannot mix list entries and named keys",
    ", 1\tkey 2": "line 1: cannot mix list entries and named keys",
    "key 1\t, 2": "line 1: cannot mix list entries and named keys",
    ", 1\n\n comment\nkey 2": "line 4: cannot mix list entries and named keys",
    "first\tname A\nsecond\t, B\nsecond\tname C\nfirst\t, D": "line 3: cannot mix list entries and named keys",  # source order, not tree traversal order
    ", 1\nkey 2\nbad|key 3": "line 2: cannot mix list entries and named keys",  # fail before later syntax errors
    "a,\nb\t, 1\tkey 2": "line 2: cannot mix list entries and named keys",
    "a,\n\n\tb,\n\tc\t, 1\tkey 2": "line 4: cannot mix list entries and named keys",
    ", 1\tkey 2\ta,\nb 3": "line 1: cannot mix list entries and named keys",
    ", 1\nkey,\nother 2": "line 2: cannot mix list entries and named keys",
    "a\tvalue 1\na,\nb\tvalue\tchild 2": "line 3: cannot replace a string with a container",
    "a\tvalue\tchild 1\na,\nb\tvalue 2": "line 3: cannot replace a container with a string",
    "a,\nb 1\tbad|key 2": "line 2: invalid key 'bad|key'",
    "a 1\na\tchild 2": "line 2: cannot replace a string with a container",
    "a\tchild 1\na 2": "line 2: cannot replace a container with a string",
    "a\na 2": "line 2: cannot replace a container with a string",
    "a 1\na\t, 2": "line 2: cannot replace a string with a container",
    "a\t, 1\na 2": "line 2: cannot replace a container with a string",
    ",\n\tleaf 1\n\tleaf\tchild 2": "line 3: cannot replace a string with a container",
    ",,": "invalid key ',,'",
}


def test_comma_whitespace():
    """Command (runs Node). Both parsers agree on named-key commas, anonymous lists, and type errors."""
    js_results = json.loads(run(
        "node", "-e",
        "const d = require('./dtab.js'); console.log(JSON.stringify(%s.map(t => { try { return d.parse(t) } catch (e) { return e.message.replace(/\"/g, \"'\") } })))"
        % json.dumps(list(COMMA_CASES)),
    ))
    for (text, expected), js_result in zip(COMMA_CASES.items(), js_results):
        if isinstance(expected, (dict, list)):
            assert dtab.parse(text) == expected, "%r: dtab.py gives %r" % (text, dtab.parse(text))
            assert js_result == expected, "%r: dtab.js gives %r" % (text, js_result)
            assert dtab.parse(dtab.stringify(expected)) == expected, repr(text)
        else:
            raises_value_error(lambda: dtab.parse(text), expected)
            assert isinstance(js_result, str) and expected in js_result, "%r: dtab.js gives %r" % (text, js_result)


def test_path_blocks():
    """Command (runs Node). Inline/deep headers agree; trailing tabs are harmless outside string bodies."""
    expected = {"A": {"B": {"code": "Some Code Here"}}}
    variants = [
        "A\tB\tcode py\n\tSome Code Here",
        "A\tB\n\tcode py\n\t\tSome Code Here",
        "A\tB\t\n\tcode py\n\t\tSome Code Here",
        "A\t\tB\t\tcode py\t\t\n\tSome Code Here",
        "A\tB\t \n\tcode py\t note\t\n\t\tSome Code Here",
    ]
    js_trees = json.loads(run("node", "-e", "console.log(JSON.stringify(%s.map(require('./dtab.js').parse)))" % json.dumps(variants)))
    for text, js_tree in zip(variants, js_trees):
        assert dtab.parse(text) == expected, repr(text)
        assert js_tree == expected, repr(text)
    assert dtab.parse("A\tB \n\tcode py") == {"A": {"B": "code py"}}, "a trailing space still marks a leaf"
    for suffix in ["", "\t", "\t note\t"]:
        text = "hello world\tmoose meat" + suffix + "\n\tworld happy"
        expected = {"hello": "world", "moose": "world happy"}
        assert dtab.parse(text) == expected, repr(text)
        assert json.loads(run("node", "-e", "console.log(JSON.stringify(require('./dtab.js').parse(%s)))" % json.dumps(text))) == expected


def case_selections(selections):
    """Pure function. A case's selections as dtab.py takes them: a null end column is math.inf."""
    return [tuple(math.inf if value is None else value for value in selection) for selection in selections]


def moved_selections(selections, remove, at, stay):
    """
    Pure function. Selections moved over a comment toggle's edits the way editors move them: past every space
    inserted before them, back over every one removed before them. A position right where a space goes in
    stays in front of it (stay=True) or moves past it, the two ways editors do it.

    Examples:
        >>> moved_selections([(0, 2, 0, 3)], False, [(0, 0), (0, 2)], True)
        [(0, 3, 0, 5)]
        >>> moved_selections([(0, 2, 0, 3)], False, [(0, 0), (0, 2)], False)
        [(0, 4, 0, 5)]
    """
    def moved(line, column):
        edits = [edit for edit_line, edit in at if edit_line == line]
        if remove:
            return column - sum(edit < column for edit in edits)
        return column + sum(edit < column or (edit == column and not stay) for edit in edits)
    return [(sl, moved(sl, sc), el, moved(el, ec)) for sl, sc, el, ec in selections]


def random_comment_case(rng, max_selections):
    """Near-pure function (advances rng). Random lines of COMMENT_ALPHABET, and random selections over them, a fifth of them carets."""
    lines = ["".join(rng.choice(COMMENT_ALPHABET) for _ in range(rng.randint(0, 9))) for _ in range(rng.randint(1, 5))]
    selections = []
    for _ in range(rng.randint(1, max_selections)):
        start = (rng.randrange(len(lines)),)
        start += (rng.randint(0, len(lines[start[0]])),)
        end = start if rng.random() < 0.2 else (rng.randrange(len(lines)),)
        if len(end) == 1:
            end += (None if rng.random() < 0.1 else rng.randint(0, len(lines[end[0]])),)
        first, last = sorted([start, end], key=lambda position: (position[0], math.inf if position[1] is None else position[1]))
        selections.append([first[0], 0 if first[1] is None else first[1], last[0], last[1]])
    return {"lines": lines, "selections": selections}


def test_comment_toggle():
    """
    Command (runs Node). The comment toggle of dtab.py and dtab.js: the hand-written cases of
    test/comment_cases.json; then random documents of tabs, spaces, commas, multibyte characters and non-breaking
    spaces under random selections: only spaces at entry starts change; toggling again, with the selections moved
    as either kind of editor moves them, gives the lines back unless everything touched is still a comment;
    dtab.js gives what dtab.py gives; and commenting every line of any document, the samples included, parses to
    {} in both, and toggling back gives the document.
    """
    for case in COMMENT_CASES:
        got = dtab.toggle_comments(case["lines"], case_selections(case["selections"]))
        assert got == case["expected"], "%s: got %r" % (case["name"], got)
    rng = random.Random(1234)
    cases = COMMENT_CASES + [random_comment_case(rng, 3) for _ in range(RANDOM_COMMENT_CASES)]
    for path in sorted((ROOT / "test" / "samples").glob("*.dtab")):
        lines = path.read_text().split("\n")
        cases.append({"name": path.name, "lines": lines, "selections": [[0, 0, len(lines) - 1, None]], "everything": True})
    for case in cases:
        lines, selections = case["lines"], case_selections(case["selections"])
        remove, at = dtab.comment_toggle(lines, selections)
        once = dtab.toggle_comments(lines, selections)
        for line, column in at:
            assert (column == 0 or lines[line][column - 1] == "\t") and lines[line][column:].split("\t")[0].strip(" "), (case, line, column)
            assert not remove or lines[line][column] == " ", (case, line, column)
        assert [line.replace(" ", "") for line in once] == [line.replace(" ", "") for line in lines], ("only spaces change", case)
        for stay in [True, False]:
            moved = moved_selections(selections, remove, at, stay)
            again_remove, _ = dtab.comment_toggle(once, moved)
            again = dtab.toggle_comments(once, moved)
            assert again == lines or (remove and again_remove), ("toggling twice", stay, case, once, again)
        case["expected_py"] = once
        if case.get("everything") and not remove:
            assert dtab.parse("\n".join(once)) == {}, ("commented everything", case["name"])
    with tempfile.TemporaryDirectory() as directory:
        cases_file = Path(directory) / "cases.json"
        cases_file.write_text(json.dumps([{"lines": case["lines"], "selections": case["selections"]} for case in cases]))
        js_results = json.loads(run("node", "test/comment_toggle.js", str(cases_file)))
    for case, js_result in zip(cases, js_results):
        assert js_result["lines"] == case["expected_py"], ("dtab.js disagrees", case, js_result["lines"])
        if case.get("everything"):
            assert js_result["parsed"] == {}, ("dtab.js: commented everything", case["name"], js_result["parsed"])


def test_js_suite():
    subprocess.run(["node", "test/test_dtab.js"], check=True, cwd=ROOT)


def vim(*commands, timeout=None):
    """Query (runs vim headless). Runs the -c commands in order in a clean vim, within timeout seconds, and returns nothing."""
    arguments = ["vim", "-N", "-u", "NONE", "-i", "NONE", "-n", "-es", "-c", "set shortmess+=A"]  # -n, +=A: no swap files, no ATTENTION prompt
    for command in commands:
        arguments += ["-c", command]
    subprocess.run(arguments + ["-c", "qa!"], check=True, cwd=ROOT, timeout=timeout)


def test_vim_highlighting():
    with tempfile.TemporaryDirectory() as directory:
        out = Path(directory) / "highlights.txt"
        vim("syntax on", "source dtab.vim", "edit " + str(HIGHLIGHT_SAMPLE),
            "source test/dump_highlights.vim", "call DumpHighlights('%s')" % out)
        got = out.read_text()
    expected = (ROOT / "test" / "expected" / "highlight.txt").read_text()
    assert got == expected, "vim highlighting differs:\nexpected:\n%s\ngot:\n%s" % (expected, got)


def test_vim_list_key_styles():
    """
    Command. Runs Vim to verify list commas have type colors and bold GUI/terminal styles.

    >>> # test_vim_list_key_styles() -> None; wrong styles raise AssertionError.
    """
    with tempfile.TemporaryDirectory() as directory:
        sample = Path(directory) / "styles.dtab"
        sample.write_text("matrix\n\t,\t, 1\nstrings\n\t, sql\n\t\tSELECT 1\nrecords\n\t,\n\t\tname Ada\nfanout\ta,b value\n")
        out = Path(directory) / "styles.txt"
        vim("syntax on", "source dtab.vim", "edit " + str(sample),
            "let styles=[] | for [line,col] in [[2,2],[2,4],[4,2],[7,2],[9,9]] | let id=synID(line,col,1)"
            " | call add(styles,[synIDattr(id,'name'),synIDattr(synIDtrans(id),'fg#','gui'),"
            "synIDattr(synIDtrans(id),'bold','gui'),synIDattr(synIDtrans(id),'bold','cterm')]) | endfor",
            "call writefile(map(styles,'json_encode(v:val)'), '%s')" % out)
        styles = [json.loads(line) for line in out.read_text().splitlines()]
    assert styles[:4] == [
        ["dtabListObjectKey", "#d787d7", "1", "1"], ["dtabListLeafKey", "#5fd7ff", "1", "1"],
        ["dtabListLeafKey", "#5fd7ff", "1", "1"], ["dtabListObjectKey", "#d787d7", "1", "1"],
    ], styles
    assert styles[4][0] == "dtabComma" and styles[4][2:] == ["", ""], styles[4]


def test_vim_embedded_languages():
    """
    A tagged multiline string (at the top level or nested) and a shebang string get the language's own groups.
    A jsonl string is a JSON value per line, and each line is colored.
    """
    with tempfile.TemporaryDirectory() as directory:
        sample = Path(directory) / "embedded.dtab"
        sample.write_text("query sql\n\tSELECT name FROM t\nconfig\tdb\n\tinit sql\n\t\tCREATE TABLE t\ns \n\t#!/bin/bash\n\techo hi\nafter 1\n"
                          "log jsonl\n\t{\"a\": 1}\n\t{\"a\": true}\nA\tB\tcode sql\t note\t\n\tSELECT name FROM t\nhello world\tmoose sql\t note\t\n\tSELECT name FROM t\n")
        out = Path(directory) / "groups.txt"
        vim("syntax on", "source dtab.vim", "edit " + str(sample),
            "call writefile([synIDattr(synID(2,2,1),'name'), synIDattr(synID(4,2,1),'name'), synIDattr(synID(5,3,1),'name'), synIDattr(synID(8,2,1),'name'), synIDattr(synID(9,1,1),'name'),"
            " synIDattr(synID(10,5,1),'name'), synIDattr(synID(11,8,1),'name'), synIDattr(synID(12,8,1),'name'),"
            " synIDattr(synID(13,5,1),'name'), synIDattr(synID(14,2,1),'name'),"
            " synIDattr(synID(15,1,1),'name'), synIDattr(synID(15,13,1),'name'), synIDattr(synID(16,2,1),'name')], '%s')" % out)
        groups = out.read_text().split()
    assert groups == ["sqlStatement", "dtabBlockKey", "sqlStatement", "shStatement", "dtabLeafKey", "dtabBlockTag", "jsonNumber", "jsonBoolean", "dtabBlockKey", "sqlStatement", "dtabLeafKey", "dtabBlockKey", "sqlStatement"], groups


def test_vim_new_language_comes_in():
    """
    Only the syntax files a file's tags and shebangs need are included, and an edit that adds a tag brings its
    language in (the syntax is set again), so the new string is colored at once. Typed in insert mode, since the
    check reads the changed lines from the '[ and '] marks, which append() and setline() leave alone.
    """
    with tempfile.TemporaryDirectory() as directory:
        sample = Path(directory) / "new_tag.dtab"
        sample.write_text("query sql\n\tSELECT name FROM t\n")
        out = Path(directory) / "result.txt"
        vim("syntax on", "source dtab.vim", "edit " + str(sample), "let g:before = copy(b:dtab_syntaxes)",
            "execute \"normal! Gorun bash\\<CR>\\techo hi\\<Esc>\"",
            "call writefile([string(g:before), string(b:dtab_syntaxes), synIDattr(synID(4, 2, 1), 'name')], '%s')" % out)
        before, after, group = out.read_text().split("\n")[:3]
    assert (before, after, group) == ("['sql']", "['sh', 'sql']", "shStatement"), (before, after, group)


def test_vim_string_indentation():
    """
    The tabs that start a string's line are dtab's: a language item running past a line's end (json's missing
    comma, `}` then `{` on the next line) leaves them in the string's color. In a jsonl string that `}` is no
    error, each line being its own value. A language pattern at the line start still matches: a Javadoc
    comment's `*`, and `#include` at a C string's top level.
    """
    with tempfile.TemporaryDirectory() as directory:
        sample = Path(directory) / "indent.dtab"
        sample.write_text("tables\n\tsnapshots\n\t\tinitial_rows jsonl\n\t\t\t{\"id\": \"multicam\"}\n\t\t\t{\"id\": \"season_titles\"}\n"
                          "doc json\n\t[\n\t\t{\"a\": 1}\n\t\t{\"a\": 2}\n\t]\n"
                          "code java\n\t/**\n\t * doc\n\t */\n"
                          "code c\n\t#include <stdio.h>\n")
        expected = [(4, 21, "dtabJsonlBracket"), (5, 1, "dtabBlock"), (8, 10, "jsonMissingCommaError"), (9, 1, "dtabBlockIndent"),
                    (13, 2, "javaCommentStar"), (16, 2, "cInclude")]   # (line, column, group)
        out = Path(directory) / "groups.txt"
        positions = ",".join("[%d,%d]" % (line, column) for line, column, _ in expected)
        vim("syntax on", "source dtab.vim", "edit " + str(sample),
            "call writefile(map([%s], {_, p -> synIDattr(synID(p[0], p[1], 1), 'name')}), '%s')" % (positions, out))
        groups = out.read_text().split()
    assert groups == [group for _, _, group in expected], groups


def test_vim_long_lines():
    """
    Long lines highlight without E363 and without vim switching to its backtracking regex engine: a string
    of space-aligned table rows, a header with a long spaced tag, and leaves with long key lists, spaced and
    not. Each once hung vim: a lookbehind tried at every column filled 'maxmempattern', and the engine
    that took over never finished. The timeout stands for that hang.
    """
    words = "  ".join("col%d" % i for i in range(300))   # about 2000 characters, inside vim's 'synmaxcol'
    keys = ", ".join("k%d" % i for i in range(300))
    text = ("table TYPE  DESCRIPTION  EXAMPLE\n" + "".join("\tfield_%d @     [Key]  str   %s\n" % (row, words) for row in range(20))
            + "tag " + words + "\n\tbody\n" + keys + " 1\n" + keys.replace(" ", "") + "\tv 1\nafter 1\n")
    with tempfile.TemporaryDirectory() as directory:
        sample = Path(directory) / "long.dtab"
        sample.write_text(text)
        out = Path(directory) / "result.txt"
        vim("syntax on", "source dtab.vim", "edit " + str(sample), "set verbose=1", "redir => g:messages",
            "call map(range(1, line('$')), {_, lnum -> synID(lnum, col([lnum, '$']) - 1, 1)})", "redir END",
            "call writefile([v:errmsg, g:messages =~# 'Switching' ? 'switched engines' : ''], '%s')" % out, timeout=60)
        errmsg, switched = out.read_text().split("\n")[:2]
    assert (errmsg, switched) == ("", ""), (errmsg, switched)


def test_vim_saved_states_survive_continued_lists():
    """
    Reading a file bottom-up (what scrolling up does) costs about what reading it top-down does, through a key
    list going on over hundreds of lines: no syntax match may run past its line's end. Vim saves no parse state
    inside such a match, so when the list was one match each of its lines read bottom-up was parsed again from
    the list's start (about 37 times the regex calls of top-down here, growing with the list; one-line matches
    give about 4). In a window it was worse: every drawn line tries to save its state, and each refusal also
    frees the state saved before it, back to the file's start, which this headless count does not show. Counts
    the regex calls :syntime reports, so the check does not depend on the machine's speed.
    """
    max_ratio = 10   # bottom-up over top-down regex calls
    text = "list\n" + "".join("\tk%d,\n" % i for i in range(300)) + "\tlast\tv 1\n" + "".join("x%d 1\n" % i for i in range(300))
    calls = ("function! Calls(lnums) abort\n    syntax clear\n    let &l:syntax = 'dtab'\n    syntime clear\n    syntime on\n"
             "    call map(copy(a:lnums), {_, lnum -> synID(lnum, 1, 1)})\n    syntime off\n"
             "    return eval(join(map(filter(split(execute('syntime report'), \"\\n\"), 'len(split(v:val)) >= 6 && v:val =~ \"^ *[0-9]\"'),"
             " 'str2nr(split(v:val)[1])'), '+'))\nendfunction\n")
    with tempfile.TemporaryDirectory() as directory:
        sample = Path(directory) / "continued.dtab"
        sample.write_text(text)
        script = Path(directory) / "calls.vim"
        script.write_text(calls)
        out = Path(directory) / "calls.txt"
        vim("syntax on", "source dtab.vim", "edit " + str(sample), "source " + str(script),
            "call writefile([Calls(range(1, line('$'))), Calls(reverse(range(1, line('$'))))], '%s')" % out, timeout=60)
        top_down, bottom_up = map(int, out.read_text().split())
    assert bottom_up <= max_ratio * top_down, (top_down, bottom_up)


def test_vim_comment_toggle():
    """
    gc and gcc toggle comments like dtab.py (test/comment_toggle.vim types them): every hand-written case with
    one selection and random cases, each toggled twice, the second time after gv or on the same line. Then the
    rest of the gestures: counts, . repeat, gc with motions, linewise and block visual selections, :DtabComment.
    """
    rng = random.Random(4321)
    cases = [case for case in COMMENT_CASES if len(case["selections"]) == 1] + [random_comment_case(rng, 1) for _ in range(RANDOM_VIM_COMMENT_CASES)]
    with tempfile.TemporaryDirectory() as directory:
        cases_file, out = Path(directory) / "cases.json", Path(directory) / "results.json"
        cases_file.write_text(json.dumps([{"lines": case["lines"], "selection": case["selections"][0]} for case in cases], ensure_ascii=False))
        vim("syntax on", "source dtab.vim", "edit " + str(Path(directory) / "x.dtab"), "source test/comment_toggle.vim",
            "call CommentCases('%s', '%s')" % (cases_file, out))
        results = json.loads(out.read_text())
    for case, (first, second) in zip(cases, results):
        selections = case_selections(case["selections"])
        remove, at = dtab.comment_toggle(case["lines"], selections)
        once = dtab.toggle_comments(case["lines"], selections)
        assert first == case.get("expected", once), ("vim's first toggle", case, first)
        assert second == dtab.toggle_comments(once, moved_selections(selections, remove, at, True)), ("vim's second toggle", case, second)

    # The pure function itself, several selections at once (vim makes those from a block), carets as the whole
    # lines gcc takes, columns in bytes
    def in_bytes(line, column):
        return VIM_MAXCOL if column is None else len(line[:column].encode("utf-8"))
    cases = COMMENT_CASES + [random_comment_case(rng, 4) for _ in range(RANDOM_VIM_COMMENT_CASES)]
    pure = [{"lines": case["lines"], "selections": [[sl, 0, el, VIM_MAXCOL] if (sl, sc) == (el, ec) else [sl, in_bytes(case["lines"][sl], sc), el, in_bytes(case["lines"][el], ec)]
                                                    for sl, sc, el, ec in case["selections"]]} for case in cases]
    with tempfile.TemporaryDirectory() as directory:
        cases_file, out = Path(directory) / "cases.json", Path(directory) / "results.json"
        cases_file.write_text(json.dumps(pure, ensure_ascii=False))
        vim("source dtab.vim", "source test/comment_toggle.vim", "call CommentTogglePure('%s', '%s')" % (cases_file, out))
        results = json.loads(out.read_text())
    for case, lines in zip(cases, results):
        assert lines == dtab.toggle_comments(case["lines"], case_selections(case["selections"])), ("vim's s:CommentToggle", case, lines)

    with tempfile.TemporaryDirectory() as directory:
        sample, out = Path(directory) / "gestures.dtab", Path(directory) / "lines.json"
        start = ["a\tb 1", "c 2", "", "d\te", "f 3", "", "g 4"]
        sample.write_text("\n".join(start) + "\n")
        steps = [   # [keys or an Ex command, the lines after it]
            ["normal 1G3gcc", [" a\t b 1", " c 2", "", "d\te", "f 3", "", "g 4"]],     # a count: three lines, the blank one untouched
            ["normal 1G.", ["a\tb 1", "c 2", "", "d\te", "f 3", "", "g 4"]],           # . repeats gcc with its count: back
            ["normal 4Ggcj", ["a\tb 1", "c 2", "", " d\t e", " f 3", "", "g 4"]],      # gc with a motion
            ["normal 4Ggcip", ["a\tb 1", "c 2", "", "d\te", "f 3", "", "g 4"]],        # gc with a text object: the paragraph
            ["normal 1GVjgc", [" a\t b 1", " c 2", "", "d\te", "f 3", "", "g 4"]],     # linewise visual
            ["normal 1GVjgc", ["a\tb 1", "c 2", "", "d\te", "f 3", "", "g 4"]],
            ["execute \"normal 1G0f\\<Tab>l\\<C-V>3jgc\"", ["a\t b 1", "c 2", "", "d\t e", "f 3", "", "g 4"]],   # a block over the second column: b and e
            ["2,5DtabComment", ["a\t b 1", " c 2", "", " d\t  e", " f 3", "", "g 4"]],   # mixed: all comment, e twice
            ["2,5DtabComment", ["a\t b 1", "c 2", "", "d\t e", "f 3", "", "g 4"]],
            ["normal 3Ggcc", ["a\t b 1", "c 2", "", "d\t e", "f 3", "", "g 4"]],       # a blank line: nothing
            ['%delete _ | call setline(1, ["ab\\tcd", "ef\\tgh"])', ["ab\tcd", "ef\tgh"]],
            ["execute \"normal 1G02|\\<C-V>j2lgc\"", [" ab\t cd", " ef\t gh"]],   # a block from the end of one entry, over the tab, into the next
        ]
        script = Path(directory) / "steps.vim"   # one file: vim takes at most 10 -c commands
        script.write_text("".join("%s\ncall writefile([json_encode(getline(1, '$'))], '%s', 'a')\n" % (command, out) for command, _ in steps))
        vim("syntax on", "source dtab.vim", "edit " + str(sample), "source " + str(script))
        states = [json.loads(line) for line in out.read_text().splitlines()]
    for (command, expected), state in zip(steps, states):
        assert state == expected, "%s: got %r, expected %r" % (command, state, expected)


def test_vim_tab_key():
    """In insert mode, Tab inside a multiline string (past the line's tabs) inserts spaces; elsewhere a tab."""
    with tempfile.TemporaryDirectory() as directory:
        sample = Path(directory) / "tab.dtab"
        sample.write_text("A\tB\thello world\tcode python\t\n\tdef f():\n\t\nafter 1\nx\n\tcode \n\t\tbody\n\t\n\n"
                          "items\n\t, python\n\t\tprint(1)\n\t,\n\t\t, x\n")
        out = Path(directory) / "lines.txt"
        vim("syntax on", "source dtab.vim", "edit " + str(sample),
            "call cursor(3, 2) | execute \"normal a\\<Tab>return 1\" | call cursor(3, 1) | execute \"normal i\\<Tab>\" | call cursor(4, 6) | execute \"normal i\\<Tab>\"",
            "call cursor(8, 1) | execute \"normal A\\<Tab>\" | call cursor(9, 1) | execute \"normal A\\<Tab>\\<Esc>A\\<Tab>\\<Esc>A\\<Tab>\"",
            "call cursor(12, 1) | execute \"normal A\\<Tab>\" | call cursor(14, 1) | execute \"normal A\\<Tab>\"",
            "call writefile([getline(3), getline(4), getline(8), getline(9), getline(12), getline(14)], '%s')" % out)
        lines = out.read_text().split("\n")
    assert lines[0] == "\t\t    return 1", repr(lines[0])   # spaces past the block's tab; a tab at the line start
    assert lines[1] == "after\t 1", repr(lines[1])          # a tab outside the block
    assert lines[2] == "\t\t", repr(lines[2])               # a whitespace line at the header's depth is structure: a tab
    assert lines[3] == "\t\t    ", repr(lines[3])           # an empty line: tabs until the line is deeper than the header, then spaces
    assert lines[4] == "\t\tprint(1)    ", repr(lines[4])    # anonymous string: spaces
    assert lines[5] == "\t\t, x\t", repr(lines[5])          # anonymous nested list: tab


def test_vim_shift_keys():
    """>> and << (and visual > <) shift block lines by four spaces, other lines by a tab."""
    with tempfile.TemporaryDirectory() as directory:
        sample = Path(directory) / "shift.dtab"
        sample.write_text("before\ncode python\n\tdef f():\n\t    return 1\n")
        out = Path(directory) / "lines.txt"
        vim("syntax on", "source dtab.vim", "edit " + str(sample),
            "execute '1normal >>' | execute '1normal <<' | execute '3normal >>' | execute '4normal <<' | execute '2normal Vjj>'",
            "execute '3normal 2>j' | execute '3normal <j' | execute '3normal >2j'",
            "call writefile(getline(1, '$'), '%s')" % out)
        lines = out.read_text().split("\n")
    assert lines[0] == "before", repr(lines[0])                 # >> gave it a tab, << took it away
    assert lines[1] == "\tcode python", repr(lines[1])          # visual > over the header and its string: tabs for all
    assert lines[2] == "\t\t        def f():", repr(lines[2])   # >> inside the block: spaces; the block's tab; then 2>j, <j, >2j: net one more level
    assert lines[3] == "\t\t    return 1", repr(lines[3])       # << removed the spaces; 2>j <j >2j: net one level


def test_vim_join():
    """J joins structure lines with a tab when the tree stays the same, refuses when a line would change parent, joins block text like vim, drops blanks, takes counts and visual ranges."""
    text = ("deltas\n\tl1\n\t\tposition\n\t\t\tx 1\n\t\t\ty .5\nafter 1\nl1\nl2\ncode python\n\tdef f():\n\t    return 1\nz 1\n\nend 1\n"
            "u\n\tobj\n\tsib 2\nlast 1\nt 1\t\n\tbody 2\nk\tleaf 1\n note\nv 1\n note\n\tw 2\n")
    with tempfile.TemporaryDirectory() as directory:
        sample = Path(directory) / "join.dtab"
        sample.write_text(text)
        out = Path(directory) / "lines.txt"
        vim("syntax on", "source dtab.vim", "edit " + str(sample),
            # 3J: object path deep to wide; join the two leaves before joining them to the path (the last leaf owns deeper lines);
            # J: refused (after 1 is a sibling of deltas); after 1 + l1: allowed, the upper
            # steps into nothing; + l2: refused, l1 steps in; string text joins like vim's J; a header keeps its text below it: refused
            "execute '1normal 3J' | execute '2normal J' | execute '1normal J' | execute '1normal J' | execute '2normal J' | execute '2normal J' | execute '5normal J' | execute '4normal J'",
            # a blank line is dropped; visual J; u + obj: refused, obj would capture sib; obj + sib: refused, obj steps in;
            # t 1<Tab> + deeper: refused, it is a block header; k<Tab>leaf 1 + a comment: allowed; v 1 + a comment that a
            # deeper line follows: refused, the joined line would be a header and w 2 its text
            "execute '6normal J' | execute '6normal VjJ' | execute '7normal J' | execute '8normal J' | execute '11normal J' | execute '13normal J' | execute '14normal J'",
            "call writefile(getline(1, '$'), '%s')" % out)
        lines = out.read_text().split("\n")[:-1]
    assert lines == ["deltas\tl1\tposition\tx 1\ty .5", "after 1\tl1", "l2", "code python", "\tdef f(): return 1", "z 1\tend 1",
                     "u", "\tobj", "\tsib 2", "last 1", "t 1\t", "\tbody 2", "k\tleaf 1\t note", "v 1", " note", "\tw 2"], lines
    joined = dtab.parse("\n".join(lines))
    expected = dtab.parse(text)
    expected["code"] = "def f(): return 1"   # the one join that changes a value: two lines of block text, joined like vim does
    assert joined == expected, joined


def test_vim_join_after_comma():
    """Command (runs Vim). J uses spaces for named-key continuations, tabs for anonymous list paths."""
    cases = [
        ("x,\ny 1\nlist\talpha,\n\tbeta,\n\tgamma\tport 80\nsame\tk,\nk2 2\n",
         "execute '1normal J' | execute '2normal 3J' | execute '3normal J'",
         ["x, y 1", "list\talpha, beta, gamma\tport 80", "same\tk, k2 2"]),
        (",\n\t, 1\n\t, 2\n,\n\t, 3\n\t, 4\n",
         "execute '2normal J' | execute '1normal J' | execute '1normal J' | execute '3normal J' | execute '2normal J'",
         [",\t, 1\t, 2", ",\t, 3\t, 4"]),
    ]
    for text, commands, expected in cases:
        with tempfile.TemporaryDirectory() as directory:
            sample = Path(directory) / "join.dtab"
            sample.write_text(text)
            out = Path(directory) / "lines.txt"
            vim("syntax on", "source dtab.vim", "edit " + str(sample), commands,
                "call writefile(getline(1, '$'), '%s')" % out)
            lines = out.read_text().split("\n")[:-1]
        assert lines == expected, lines
        assert dtab.parse("\n".join(lines)) == dtab.parse(text)


def test_vim_preview():
    """:DtabPreview opens a JSON split of the buffer's tree that follows edits (showing the parser's message when the text is broken), and closes it when repeated."""
    sample = SAMPLES[0]
    with tempfile.TemporaryDirectory() as directory:
        out = Path(directory) / "preview.txt"
        vim("syntax on", "source dtab.vim", "edit " + str(sample),
            "DtabPreview | call writefile(getbufline(b:dtab_preview, 1, '$') + ['---'], '%s')" % out,
            "call setline(1, 'bad|key 1') | doautocmd TextChanged",
            "call writefile(getbufline(b:dtab_preview, 1, '$') + ['---', getbufvar(b:dtab_preview, '&filetype')], '%s', 'a')" % out,
            "DtabPreview | call writefile([bufwinnr(b:dtab_preview)], '%s', 'a')" % out)
        tree, message, closed = out.read_text().split("---\n")
    assert json.loads(tree) == dtab.parse(sample.read_text()), "the preview is not the parsed tree"
    assert message.startswith("dtab line 1: invalid key 'bad|key'"), "the preview did not follow the edit: %r" % message
    assert closed == "json\n-1\n", "expected a json split that the second :DtabPreview closes: %r" % closed


def test_vim_plugin_shim():
    with tempfile.TemporaryDirectory() as directory:
        out = Path(directory) / "filetype.txt"
        vim("set rtp+=" + str(ROOT), "runtime! plugin/*.vim", "edit " + str(SAMPLES[0]),
            "call writefile([&filetype], '%s')" % out)
        assert out.read_text().strip() == "dtab", "plugin/dtab.vim did not set the filetype"


def test_yaml_tools():
    """Command. Runs JavaScript YAML semantic/layout tests; returns None on success."""
    subprocess.run(["node", "test/test_yaml.js"], check=True, cwd=ROOT)


def test_web_demo():
    if not (ROOT / "node_modules" / "puppeteer").is_dir():
        print("    (skipped: puppeteer not installed)")
        return
    subprocess.run(["node", "test/test_web.js"], check=True, cwd=ROOT)


def test_vscode_grammar():
    # The committed grammar and language configuration are what vscode/make_grammar.py generates.
    with tempfile.TemporaryDirectory() as directory:
        sys.path.insert(0, str(ROOT / "vscode"))
        import make_grammar  # noqa: E402
        for written in make_grammar.write(directory):
            committed = ROOT / "vscode" / Path(written).relative_to(directory)
            assert Path(written).read_text() == committed.read_text(), "%s is stale: run python vscode/make_grammar.py" % committed
    if not (ROOT / "node_modules" / "vscode-textmate").is_dir():
        print("    (skipped: vscode-textmate not installed)")
        return
    subprocess.run(["node", "test/test_vscode.js"], check=True, cwd=ROOT)


def test_vscode_live():
    """The JSON preview inside the installed VS Code (test/test_vscode_live.js), skipped without @vscode/test-electron or the app."""
    if not (ROOT / "node_modules" / "@vscode" / "test-electron").is_dir() or not Path("/Applications/Visual Studio Code.app").is_dir():
        print("    (skipped: @vscode/test-electron or VS Code not installed)")
        return
    subprocess.run(["node", "test/test_vscode_live.js"], check=True, cwd=ROOT)


if __name__ == "__main__":
    for test in [test_doctests, test_skill_examples, test_readers_agree, test_round_trips, test_key_rule, test_comma_whitespace, test_path_blocks, test_js_suite,
                 test_comment_toggle,
                 test_vim_highlighting, test_vim_list_key_styles, test_vim_embedded_languages, test_vim_new_language_comes_in, test_vim_string_indentation, test_vim_long_lines, test_vim_saved_states_survive_continued_lists, test_vim_comment_toggle, test_vim_tab_key, test_vim_shift_keys, test_vim_join, test_vim_join_after_comma,
                 test_vim_preview, test_vim_plugin_shim, test_yaml_tools, test_web_demo, test_vscode_grammar, test_vscode_live]:
        test()
        print("ok  " + test.__name__)
    print("All dtab tests passed")
