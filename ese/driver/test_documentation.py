"""Protect published links, example isolation and the M8 reproduction contract."""
import shutil
import subprocess
import sys

import pytest

from research.loader import reproduce
from tools import check_docs, verify_delivery


def test_delivered_links():
    check_docs.check_links(check_docs.ROOT)


def test_workspace_documentation_coverage(tmp_path):
    pages = {"AISTART.md", "ese/docs/PLAN.md", "esey/docs/esey.md",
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
    framework.write_text("[old path](../../docs/PLAN.md)", encoding="utf-8")
    with pytest.raises(ValueError, match="esey/docs/esey.md"):
        check_docs.check_links(tmp_path)


def test_delivery_does_not_inherit_source_index(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "source.index"))
    assert "GIT_INDEX_FILE" not in verify_delivery.environment(tmp_path)


@pytest.mark.parametrize("preface", ["# ESE", "# ESE\n\n简介\n\n![封面](cover.png)"])
def test_readme_language_switch_and_sync(tmp_path, capfd, preface):
    home = tmp_path / "README.md"
    source = tmp_path / "README.zh-CN.md"
    chinese = "```python\nprint('zh')\n```\n"
    english = "```python\nprint('en')\n```\n"
    original = (f"{preface}\n\n{check_docs.ZH_SECTION}旧稿\n\n</details>\n\n"
                f"{check_docs.EN_SECTION}{english}\n</details>\n")
    home.write_text(original, encoding="utf-8")
    source.write_text("# ESE\n\n[English](README.md) · **简体中文**\n\n" + chinese, encoding="utf-8")
    with pytest.raises(ValueError, match="--sync-readme"):
        check_docs.check_readme(tmp_path)
    check_docs.check_readme(tmp_path, sync=True)
    assert home.read_text(encoding="utf-8") == original.replace("旧稿\n", chinese)
    check_docs.run_examples(tmp_path, [home.name, source.name])
    output = capfd.readouterr().out.splitlines()
    assert [line for line in output if line in {"zh", "en"}] == ["en", "zh"]
    home.write_text("[简体中文](README.zh-CN.md)\n", encoding="utf-8")
    with pytest.raises(ValueError, match="inline"):
        check_docs.check_links(tmp_path)


def test_local_paths_anchors_and_code_fences(tmp_path):
    page = tmp_path / "README.md"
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
