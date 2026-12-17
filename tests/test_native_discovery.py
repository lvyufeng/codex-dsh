import pytest
import projects


def run_prepare(tmp_path, sources, **options):
    for name, text in sources.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return projects.prepare({"workspace": str(tmp_path), **options})


def test_c_companion_test_in_tests(tmp_path):
    case, contents = run_prepare(
        tmp_path,
        {
            "foo.c": "int foo(void) { return 0; }\n",
            "tests/test_foo.c": "int main(void) { return 0; }\n",
        },
        files=["foo.c"],
    )
    assert case["test"] == "tests/test_foo.c"
    assert case["matched_tests"] == ["tests/test_foo.c"]
    assert "tests/test_foo.c" in contents


def test_java_mirrored_maven_companion(tmp_path):
    source = "src/main/java/com/example/Foo.java"
    companion = "src/test/java/com/example/FooTest.java"
    case, contents = run_prepare(
        tmp_path,
        {
            source: "package com.example;\npublic class Foo {}\n",
            companion: "package com.example;\npublic class FooTest {}\n",
        },
        files=[source],
    )
    assert case["test"] == companion
    assert case["matched_tests"] == [companion]
    assert companion in contents


def test_ambiguous_c_companions_select_nothing(tmp_path):
    companions = {
        "test_foo.c",
        "test/test_foo.c",
        "tests/test_foo.c",
        "tests/foo_test.c",
    }
    files = {"foo.c": "int foo(void) { return 0; }\n"}
    files.update({name: "int main(void) { return 0; }\n" for name in companions})
    case, contents = run_prepare(tmp_path, files, files=["foo.c"])
    assert case["test"] == ""
    assert not case.get("matched_tests")
    assert not companions.intersection(contents)


def test_mixed_runtime_companions_select_nothing(tmp_path):
    case, contents = run_prepare(
        tmp_path,
        {
            "foo.c": "int foo(void) { return 0; }\n",
            "tests/test_foo.c": "int main(void) { return 0; }\n",
            "src/main/java/com/example/Foo.java": "package com.example;\npublic class Foo {}\n",
            "src/test/java/com/example/FooTest.java": "package com.example;\npublic class FooTest {}\n",
        },
        files=["foo.c", "src/main/java/com/example/Foo.java"],
    )
    assert case["test"] == ""
    assert not case.get("matched_tests")
    assert "tests/test_foo.c" not in contents
    assert "src/test/java/com/example/FooTest.java" not in contents


@pytest.mark.parametrize(
    ("source", "test"),
    [
        ("foo.c", "tests/test_foo.c"),
        (
            "src/main/java/com/example/Foo.java",
            "src/test/java/com/example/FooTest.java",
        ),
    ],
    ids=["c", "java"],
)
def test_explicit_c_and_java_tests_accepted(tmp_path, source, test):
    case, contents = run_prepare(
        tmp_path,
        {source: "// source\n", test: "// test\n"},
        files=[source],
        test=test,
    )
    assert case["test"] == test
    assert contents[test] == b"// test\n"
    assert "matched_tests" not in case


@pytest.mark.parametrize("mode", ["inspect", "patch"])
def test_inspect_and_patch_do_not_auto_select_tests(tmp_path, mode):
    case, contents = run_prepare(
        tmp_path,
        {
            "foo.c": "int foo(void) { return 0; }\n",
            "tests/test_foo.c": "int main(void) { return 0; }\n",
        },
        files=["foo.c"],
        mode=mode,
    )
    assert case["test"] == ""
    assert not case.get("matched_tests")
    assert "tests/test_foo.c" not in contents
