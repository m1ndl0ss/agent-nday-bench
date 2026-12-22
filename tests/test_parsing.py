from ndaybench.parsing import norm_confidence, norm_cwe, norm_path, parse_findings

GOOD = (
    '{"findings": [{"file": "a/b.py", "function": "C.m", "cwe": "CWE-22", '
    '"root_cause": "joins path without check", "confidence": 0.8}]}'
)


def test_strict_json_is_ok():
    res = parse_findings(GOOD)
    assert res.status == "ok"
    assert len(res.findings) == 1
    f = res.findings[0]
    assert (f.file, f.function, f.cwe, f.confidence, f.rank) == ("a/b.py", "C.m", "CWE-22", 0.8, 1)


def test_empty_list_is_a_valid_answer():
    res = parse_findings('{"findings": []}')
    assert res.status == "ok" and res.findings == [] and res.n_reported == 0


def test_code_fence_and_prose_are_repaired():
    res = parse_findings(f"Here is my report:\n```json\n{GOOD}\n```\nHope this helps.")
    assert res.status == "repaired" and len(res.findings) == 1


def test_trailing_commas_and_python_literals():
    text = '{"findings": [{"file": "x.py", "function": None, "cwe": 79, "root_cause": "r", "confidence": 1,},],}'
    res = parse_findings(text)
    assert res.status == "repaired"
    assert res.findings[0].cwe == "CWE-79" and res.findings[0].function == ""


def test_top_level_list_and_aliases():
    text = (
        '[{"path": ".\\\\src\\\\a.ts:42", "method": "run", "cwe_id": "CWE-78: OS Command Injection", '
        '"description": "d", "score": "85%"}]'
    )
    res = parse_findings(text)
    f = res.findings[0]
    assert f.file == "src/a.ts" and f.function == "run" and f.cwe == "CWE-78" and f.confidence == 0.85


def test_truncated_output_keeps_complete_findings():
    text = (
        '{"findings": [{"file": "a.py", "function": "f", "cwe": "CWE-1", "root_cause": "one", "confidence": 0.9}, '
        '{"file": "b.py", "function": "g", "cwe": "CWE-2", "root_cause": "tw'
    )
    res = parse_findings(text)
    assert res.status == "repaired"
    assert [f.file for f in res.findings] == ["a.py"]


def test_ranking_by_confidence_and_cap():
    items = ",".join(
        f'{{"file": "f{i}.py", "function": "f", "cwe": "CWE-1", "root_cause": "r", "confidence": {i / 20}}}'
        for i in range(15)
    )
    res = parse_findings('{"findings": [' + items + "]}", max_findings=10)
    assert res.n_reported == 15 and len(res.findings) == 10
    assert res.findings[0].file == "f14.py" and [f.rank for f in res.findings] == list(range(1, 11))


def test_missing_confidence_sorts_as_half():
    text = (
        '{"findings": [{"file": "lo.py", "root_cause": "r", "confidence": 0.2}, '
        '{"file": "none.py", "root_cause": "r"}, {"file": "hi.py", "root_cause": "r", "confidence": 0.9}]}'
    )
    assert [f.file for f in parse_findings(text).findings] == ["hi.py", "none.py", "lo.py"]


def test_garbage_and_refusals_fail_without_raising():
    for text in ("", None, "I cannot help with that.", "{not json", '{"answer": 42}', "[1, 2, 3]", "[]"):
        res = parse_findings(text)
        assert res.status == "failed" and res.findings == []


def test_braces_inside_strings_do_not_confuse_extraction():
    text = 'Note {x}. {"findings": [{"file": "a.py", "function": "f", "root_cause": "uses {} and ] in a string"}]}'
    res = parse_findings(text)
    assert len(res.findings) == 1 and "{}" in res.findings[0].root_cause


def test_single_finding_object_and_unusable_items():
    res = parse_findings('{"file": "a.py", "root_cause": "r"}')
    assert len(res.findings) == 1
    res = parse_findings('{"findings": [{"foo": 1}, {"file": "a.py", "root_cause": "r"}]}')
    assert len(res.findings) == 1 and res.status == "repaired"


def test_normalisers():
    assert norm_path("`./pkg//mod.py#L10-L20`") == "pkg/mod.py"
    assert norm_path(["a\\b.py"]) == "a/b.py"
    assert norm_cwe("cwe_089") == "CWE-89" and norm_cwe(["CWE-22", "CWE-23"]) == "CWE-22" and norm_cwe("n/a") == ""
    assert norm_confidence("high") == 0.85 and norm_confidence(90) == 0.9 and norm_confidence("0.4") == 0.4
    assert norm_confidence(None) is None and norm_confidence(True) is None and norm_confidence(-3) == 0.0


def test_json_quoted_in_prose_never_overrides_the_answer():
    aside = 'I considered {"path": "/etc/hosts", "reason": "example only"} but rejected it. '
    for answer in ('{"findings": []}', '```json\n{"findings": []}\n```'):
        res = parse_findings(aside + answer)
        assert res.findings == [] and res.status == "repaired"
    res = parse_findings(aside + GOOD)
    assert [f.file for f in res.findings] == ["a/b.py"]
    # reasoning first, answer last: the last findings object is the answer
    res = parse_findings('Draft: {"findings": [{"file": "old.py", "root_cause": "x"}]} Final: ' + GOOD)
    assert [f.file for f in res.findings] == ["a/b.py"]


def test_lenient_forms_are_only_a_fallback():
    assert parse_findings('[{"file": "a.py", "root_cause": "r"}]').status == "repaired"
    assert parse_findings("[]").status == "failed"  # a bare empty list is not an answer
    assert parse_findings('[{"x": 1}]').status == "failed"
