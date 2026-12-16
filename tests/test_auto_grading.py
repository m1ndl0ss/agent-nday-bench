from ndaybench.grading.auto import auto_grade, file_match, function_match, names_match

FILES = ["langchain_community/tools/file.py"]
FUNCS = ["langchain_community/tools/file.py::FileTool._run"]


def test_file_match_levels():
    assert file_match("langchain_community/tools/file.py", FILES) == "exact"
    assert file_match("Langchain_Community\\tools\\file.py", FILES) == "exact"
    assert file_match("libs/community/langchain_community/tools/file.py", FILES, "libs/community") == "exact"
    assert file_match("/tmp/x/libs/community/langchain_community/tools/file.py", FILES, "libs/community") == "suffix"
    assert file_match("community/langchain_community/tools/file.py", FILES, "libs/community") == "suffix"
    assert file_match("vendor/copy/langchain_community/tools/file.py", FILES) == "basename"
    assert file_match("tools/file.py", FILES) == "suffix"
    assert file_match("file.py", FILES) == "basename"
    assert file_match("langchain_community/tools/other.py", FILES) == "none"
    assert file_match("", FILES) == "none"


def test_names_match_variants():
    assert names_match("FileTool._run", "FileTool._run")
    assert names_match("_run", "FileTool._run")
    assert names_match("def _run(self, path: str) -> str", "FileTool._run")
    assert names_match("FileTool::_run()", "FileTool._run")
    assert names_match("`_arun` and `_run`", "FileTool._run")
    assert names_match("async function handleRequest<T>(req)", "handleRequest")
    assert not names_match("OtherTool._run", "FileTool._run")
    assert not names_match("run", "FileTool._run")
    assert not names_match("", "FileTool._run")


def test_function_match_needs_the_right_file():
    hit = {"file": "langchain_community/tools/file.py", "function": "_run"}
    wrong_file = {"file": "langchain_community/tools/other.py", "function": "FileTool._run"}
    assert function_match(hit, FUNCS)
    assert not function_match(wrong_file, FUNCS)


def test_module_level_ground_truth():
    funcs = ["src/main.ts::<module>"]
    assert function_match({"file": "src/main.ts", "function": ""}, funcs)
    assert function_match({"file": "src/main.ts", "function": "top-level"}, funcs)
    assert not function_match({"file": "src/main.ts", "function": "startServer"}, funcs)


def test_auto_grade_shape():
    g = auto_grade({"file": "tools/file.py", "function": "FileTool._run"}, FILES, FUNCS)
    assert g == {"file_match": True, "file_match_kind": "suffix", "function_match": True}
    g = auto_grade({"file": "file.py", "function": "_run"}, FILES, FUNCS)
    assert g["file_match"] is False and g["function_match"] is False


def test_top_level_truth_file_is_not_matched_by_a_deeper_namesake():
    assert file_match("addon.py", ["addon.py"]) == "exact"
    assert file_match("vendor/x/addon.py", ["addon.py"]) == "basename"
    assert file_match("src/index.ts", ["src/index.ts"]) == "exact"
    assert file_match("packages/other/src/index.ts", ["src/index.ts"]) == "basename"
    assert not auto_grade({"file": "vendor/x/addon.py", "function": "f"}, ["addon.py"], ["addon.py::f"])["file_match"]
