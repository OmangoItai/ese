"""Protect published links, example isolation and the M8 reproduction contract."""
import shutil
import subprocess
import sys

import pytest

from research.loader import reproduce
from tools import check_docs, run_gates, verify_delivery


def test_delivered_links():
    check_docs.check_links(check_docs.ROOT)


def test_workspace_documentation_coverage(tmp_path):
    pages = {"AISTART.md", "ese/docs/PLAN.md", "esey/docs/esey.md", check_docs.SKILL,
             "ese/docs/design/history/PLAN-M0-C6.md", "esey/docs/history/PLAN-P1-P7.md",
             "tools/README.md", "research/loader/README.md"}
    assert pages <= verify_delivery.REQUIRED
    for name in pages | {"ese/kernel/target/ignored.md"}:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# Example\n", encoding="utf-8")
    assert {p.relative_to(tmp_path).as_posix() for p in check_docs.pages(tmp_path)} == pages
    framework = tmp_path / "esey/docs/esey.md"
    framework.write_text("[engine](../../ese/docs/PLAN.md#example)", encoding="utf-8")
    check_docs.check_links(tmp_path)
    with pytest.raises(ValueError, match="Unscanned Markdown.*ignored.md"):
        check_docs.check_links(tmp_path, clean_export=True)
    framework.write_text("[old path](../../docs/PLAN.md)", encoding="utf-8")
    with pytest.raises(ValueError, match="esey/docs/esey.md"):
        check_docs.check_links(tmp_path)


def test_teaching_inventory_and_optional_examples(tmp_path):
    root = check_docs.ROOT
    samples = {p.stem for p in (root / "esey/examples").glob("*.py")}
    assert samples == verify_delivery.SAMPLES
    assert {f"esey/examples/{name}.py" for name in samples} <= verify_delivery.REQUIRED
    for language in ("en", "zh-CN"):
        diagrams = {f"ese/docs/images/{language}/stress-{name}.svg"
                    for name in ("capacity", "endurance", "memory", "runtime")}
        assert diagrams <= verify_delivery.REQUIRED
    for name, count in [(check_docs.SKILL, 3), (check_docs.BOOKSTORE, 1),
                        (check_docs.GUIDE, 3), ("README.md", 6)]:
        assert len(check_docs.example_blocks(root, root / name, esey=True)) == count
        assert not check_docs.example_blocks(root, root / name)
    skill = tmp_path / check_docs.SKILL
    skill.parent.mkdir(parents=True)
    skill.write_text("# Missing examples", encoding="utf-8")
    with pytest.raises(ValueError, match="unexpected number"):
        check_docs.run_examples(tmp_path, esey=True)


def test_index_rejects_missing_or_unlisted_example(tmp_path, monkeypatch):
    example = "esey/examples/steel.py"
    monkeypatch.setattr(verify_delivery, "REQUIRED", {example})
    monkeypatch.setattr(verify_delivery, "manifest", lambda _: b"")
    with pytest.raises(ValueError, match="steel.py"):
        verify_delivery.export_index(tmp_path, tmp_path)
    monkeypatch.setattr(verify_delivery, "manifest", lambda _: (
        b"100644 abc 0\tesey/examples/steel.py\0" b"100644 def 0\tesey/examples/new.py\0"))
    with pytest.raises(ValueError, match="new.py"):
        verify_delivery.export_index(tmp_path, tmp_path)


def test_delivery_does_not_inherit_source_index(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "source.index"))
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k only_one_test")
    env = verify_delivery.environment(tmp_path)
    assert "GIT_INDEX_FILE" not in env and "PYTEST_ADDOPTS" not in env
    assert "PYTEST_ADDOPTS" not in run_gates._pytest_environment()
    for folder in verify_delivery.TEST_MODULES:
        for path in (check_docs.ROOT / folder).glob("test_*.py"):
            assert path.relative_to(check_docs.ROOT).as_posix() in verify_delivery.REQUIRED


@pytest.mark.parametrize("preface", ["# ese", "# ese\n\n简介\n\n![封面](cover.png)"])
def test_readme_language_switch(tmp_path, preface):
    home = tmp_path / "README.md"
    original = (f"{preface}\n\n{check_docs.ZH_SECTION}中文正文\n\n</details>\n\n"
                f"{check_docs.EN_SECTION}English text\n\n</details>\n")
    home.write_text(original, encoding="utf-8")
    first_english = check_docs.check_readme(tmp_path)
    assert original.splitlines()[first_english - 1] == "English text"
    assert home.read_text(encoding="utf-8") == original
    for broken in ("# ese\n", original.replace("中文正文", ""), original.replace("English text", ""),
                   original.replace(' open>', '>')):
        home.write_text(broken, encoding="utf-8")
        with pytest.raises(ValueError, match="inline"):
            check_docs.check_links(tmp_path)


def test_readme_examples_are_isolated_by_language(monkeypatch):
    runs = []

    def record(root, page, blocks, *, esey, english=False):
        if page == root / "README.md":
            assert esey
            runs.append((english, check_docs.bakery_example(root, blocks)))

    monkeypatch.setattr(check_docs, "run_example_group", record)
    check_docs.run_examples(check_docs.ROOT, esey=True)
    assert [english for english, _ in runs] == [False, True]
    for (_, source), bread in zip(runs, ("面包", "Bread")):
        assert f'shop.stock["{bread}"]' in source
        assert source.count("def make_bread(") == 1
        assert source.count("def bakery(") == 1
        assert "def allocate(" not in source


def test_readme_requires_three_examples_per_language(tmp_path):
    block = "```python esey\npass\n```\n"
    (tmp_path / "README.md").write_text(
        f"# ese\n\n{check_docs.ZH_SECTION}{block * 2}\n</details>\n\n"
        f"{check_docs.EN_SECTION}{block * 4}\n</details>\n", encoding="utf-8")
    with pytest.raises(ValueError, match="per language"):
        check_docs.run_examples(tmp_path, esey=True)


def test_local_paths_anchors_and_code_fences(tmp_path):
    page = tmp_path / "index.md"
    chapter = tmp_path / "guide.md"
    chapter.write_text("# 2. Plans 与 `API`\n## Repeat\n## Repeat\n<a id=\"old\"></a>\n", encoding="utf-8")
    page.write_text("[page](guide.md#2-plans-与-api) [again](guide.md#repeat-1) [old](guide.md#old)\n"
                    "```text\n[ignored](missing.md)\n```\n", encoding="utf-8")
    check_docs.check_links(tmp_path)
    page.write_text("[a](guide.md#absent) ![b](missing.svg) [c](../outside) [d](Guide.md)")
    with pytest.raises(ValueError) as error:
        check_docs.check_links(tmp_path)
    for link in ("guide.md#absent", "missing.svg", "../outside", "Guide.md"):
        assert link in str(error.value)


def test_examples_share_page_setup_but_not_files(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONOPTIMIZE", "1")
    page = tmp_path / "README.md"
    other = tmp_path / "other.md"
    page.write_text("```python\nfrom pathlib import Path\nx = 2\n```\n"
                    "```python\nPath('out').write_text(str(x))\n```")
    other.write_text("```python\nfrom pathlib import Path\nassert not Path('out').exists()\n```")
    check_docs.run_examples(tmp_path, [page.name, other.name])
    assert not (tmp_path / "out").exists()
    other.write_text("```python\nassert False\n```")
    with pytest.raises(subprocess.CalledProcessError):
        check_docs.run_examples(tmp_path, [other.name])
    page.write_text("```python\npass")
    with pytest.raises(ValueError, match="unclosed"):
        check_docs.parse(page)


def test_index_omissions_and_local_files(tmp_path, monkeypatch):
    root, dest = tmp_path / "project", tmp_path / "clean"
    root.mkdir()
    dest.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    monkeypatch.setattr(verify_delivery, "REQUIRED", {"README.md"})
    page = root / "README.md"
    page.write_text("tracked")
    with pytest.raises(ValueError, match="Missing from Git index"):
        verify_delivery.export_index(root, dest)
    subprocess.run(["git", "add", "README.md"], cwd=root, check=True)
    page.write_text("changed but unstaged")
    (root / "local.txt").write_text("local")
    assert set(verify_delivery.export_index(root, dest)) == {"README.md"}
    assert (dest / "README.md").read_text() == "tracked"
    assert not (dest / "local.txt").exists()


def test_recompute_detects_drift_and_preserves_prose(tmp_path, monkeypatch):
    here = tmp_path / "research/loader"
    shutil.copytree(reproduce.HERE, here, ignore=shutil.ignore_patterns("__pycache__"))
    report = here / "README.md"
    chart = here / "figures/industrial.svg"
    missing = here / "figures/small.svg"
    original = report.read_text(encoding="utf-8")
    graph = chart.read_bytes()
    monkeypatch.setattr(reproduce, "ROOT", tmp_path)
    monkeypatch.setattr(reproduce, "HERE", here)
    monkeypatch.setattr(reproduce, "REPORT", report)
    bad = "Keep this paragraph.\n" + original.replace("333,300", "333,301", 1)
    report.write_text(bad, encoding="utf-8")
    chart.write_text("stale")
    missing.unlink()
    monkeypatch.setattr(sys, "argv", ["reproduce.py"])
    with pytest.raises(SystemExit) as error:
        reproduce.main()
    assert all(name in str(error.value) for name in (chart.name, missing.name, report.name))
    assert report.read_text(encoding="utf-8") == bad and chart.read_text() == "stale"
    assert not missing.exists() and not (tmp_path / "reports").exists()
    monkeypatch.setattr(sys, "argv", ["reproduce.py", "--write", "--html"])
    reproduce.main()
    assert report.read_text(encoding="utf-8") == "Keep this paragraph.\n" + original
    assert chart.read_bytes() == graph and missing.is_file()
    assert {p.stem for p in (tmp_path / "reports/M8").glob("*.html")} == set(reproduce.CASES)
    report.write_text(original + "\n<!-- M8 scale -->", encoding="utf-8")
    with pytest.raises(ValueError, match="ambiguous table: scale"):
        reproduce.main()
