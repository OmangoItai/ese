"""Validate local Markdown links and run the repository's Python and C examples."""
from __future__ import annotations

import argparse
import html
import os
from pathlib import Path
import posixpath
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from textwrap import indent
import unicodedata
from urllib.parse import unquote, urlsplit
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
SECTIONS = ("ese/docs", "esey/docs", "esey/skills", "research", "tools")
HOMES = {"README.md", "README.zh-CN.md"}
SKILL = "esey/skills/esey/SKILL.md"
GUIDE = "esey/docs/quickstart.md"
BOOKSTORE = "research/README.md"
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
LINK = re.compile(r"""\]\((<[^>]+>|[^)\s]+)(?:\s+["'][^)]*["'])?\)|(?:href|src)=["']([^"']+)["']""")
HEADING = re.compile(r"^#{1,6} +(.*)$")
ZH_SECTION = '<details name="ese-language">\n<summary><kbd>简体中文</kbd></summary>\n\n'
EN_SECTION = '<details name="ese-language" open>\n<summary><kbd>English</kbd></summary>\n\n'


def pages(root: Path):
    files = list(root.glob("*.md"))
    for section in SECTIONS:
        files.extend((root / section).rglob("*.md"))
    return sorted(files)


def parse(page: Path):
    """Return prose lines and fenced blocks with original line numbers."""
    prose, blocks = [], []
    marker = None
    for number, line in enumerate(page.read_text(encoding="utf-8").splitlines(), 1):
        if marker:
            if line.strip() == marker:
                blocks.append((start, language, "\n".join(body) + "\n"))
                marker = None
            else:
                body.append(line)
        elif match := FENCE.match(line):
            marker, language = match[1], match[2].strip().lower()
            start, body = number + 1, []
        else:
            prose.append((number, line))
    if marker:
        raise ValueError(f"{page}:{start - 1}: unclosed code fence")
    return prose, blocks


def anchors(prose):
    """GitHub-style heading IDs and explicit anchors used in the handbooks."""
    result = set()
    for _, line in prose:
        result.update(re.findall(r'<a (?:id|name)="([^"]+)"', line))
        if match := HEADING.match(line):
            title = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", match[1])
            title = html.unescape(re.sub(r"<[^>]+>", "", title)).strip().lower()
            slug = "".join(c for c in title if c in "-_ " or
                           unicodedata.category(c)[0] in "LNM").replace(" ", "-")
            candidate, n = slug, 0
            while candidate in result:
                n += 1
                candidate = f"{slug}-{n}"
            result.add(candidate)
    return result


def check_readme(root: Path, *, sync=False):
    """Keep the inline translation in sync and return the line where English starts."""
    home = root / "README.md"
    text = home.read_text(encoding="utf-8")
    # The title, introduction and cover image are shared by both languages.
    preface, intro, sections = text.partition("\n\n" + ZH_SECTION)
    current, divider, english = sections.partition("\n</details>\n\n" + EN_SECTION)
    if (not intro or not preface.startswith("# ") or not divider or not english.endswith("\n</details>\n")
            or text.count('<details name="ese-language"') != 2):
        raise ValueError("README.md: expected inline 简体中文 and English sections, English open")

    source = (root / "README.zh-CN.md").read_text(encoding="utf-8")
    _, nav, chinese = source.partition("\n\n[English](README.md) · **简体中文**\n\n")
    if not nav or not chinese.strip():
        raise ValueError("README.zh-CN.md: missing language navigation or body")
    if current != chinese:
        if not sync:
            raise ValueError("README.md: stale Chinese section, run tools/check_docs.py --sync-readme")
        home.write_text(preface + intro + chinese + divider + english, encoding="utf-8", newline="\n")
    return (preface + intro + chinese + divider).count("\n") + 1


def check_links(root: Path, *, clean_export=False):
    root = root.resolve()
    if (root / "README.zh-CN.md").is_file():
        check_readme(root)
    docs = {p.relative_to(root).as_posix(): parse(p)[0] for p in pages(root)}
    if clean_export:
        # Only before creating the virtual environment and generated projects.
        markdown = {p.relative_to(root).as_posix() for p in root.rglob("*")
                    if p.is_file() and p.suffix.lower() == ".md"}
        if missing := markdown - docs.keys():
            raise ValueError("Unscanned Markdown: " + ", ".join(sorted(missing)))
    ids = {name: anchors(lines) for name, lines in docs.items()}
    errors, count, svg_count = [], 0, 0
    for section in SECTIONS:
        for path in (root / section).rglob("*.svg"):
            name = path.relative_to(root).as_posix()
            try:
                tree = ET.parse(path)
            except ET.ParseError as exc:
                errors.append(f"{name}: {exc}")
                continue
            svg_count += 1
            ids[name] = {node.attrib["id"] for node in tree.iter() if "id" in node.attrib}
            for node in tree.iter():
                for key, value in node.attrib.items():
                    if key.rsplit("}", 1)[-1] == "href" and value.startswith("#") and value[1:] not in ids[name]:
                        errors.append(f"{name}: missing SVG reference {value}")

    for name, lines in docs.items():
        for number, line in lines:
            for match in LINK.finditer(line):
                link = (match[1] or match[2]).strip("<>")
                url = urlsplit(link)
                if url.scheme in {"https", "http", "mailto", "data"} or url.netloc:
                    continue
                count += 1
                location = f"{name}:{number}: {link}"
                relative, anchor = unquote(url.path), unquote(url.fragment)
                target = posixpath.normpath(posixpath.join(posixpath.dirname(name), relative)) if relative else name
                path = (root / target).resolve()
                if url.scheme or not path.is_relative_to(root):
                    errors.append(f"{location} (outside repository)")
                elif not path.exists() or path.relative_to(root).as_posix() != target:
                    errors.append(f"{location} (missing or wrong case)")
                elif anchor and target in ids and anchor not in ids[target]:
                    errors.append(f"{location} (missing anchor)")
    if errors:
        raise ValueError("\n".join(errors))
    print(f"OK: {len(docs)} Markdown files, {count} local links, {svg_count} SVGs", flush=True)


def bakery_example(root, blocks):
    """Run the published functions in the complete model, with both flour costs."""
    recipe, policy, imports = (body for _, _, body in blocks)
    model = (root / "esey/examples/bakery.py").read_text(encoding="utf-8")
    before, sep, rest = model.partition("def make_bread(")
    _, trial, rest = rest.partition("def trial(")
    setup, exp, rest = rest.partition("    exp = Experiment(world)")
    _, mill, rest = rest.partition("    @exp.decide(entity=MILL)")
    market, main, _ = rest.partition('if __name__ == "__main__":')
    if not all((sep, trial, exp, mill, main)):
        raise ValueError("bakery.py: expected recipe, trial, bakery and supply strategies")
    return (imports + before + recipe + "\n" + trial + setup + indent(policy, "    ") +
            "\n" + mill + market + """
assert [trial(p, 3) for p in PRICES] == [(10, 20), (6, 24), (2, 12)]
assert [trial(p, 1) for p in PRICES] == [(10, 40), (6, 36), (2, 16)]
""")


def example_blocks(root, page, *, esey=False):
    name = page.relative_to(root).as_posix()
    blocks = parse(page)[1]
    if name == "README.md" and (root / "README.zh-CN.md").is_file():
        # The Chinese examples run separately from their source page.
        english_start = check_readme(root)
        blocks = [b for b in blocks if b[0] >= english_start]
    result = []
    for start, lang, body in blocks:
        if lang not in {"py", "python", "c", "python esey"}:
            continue
        if name in HOMES and body.startswith("def allocate("):
            continue  # Explicitly labelled pseudocode on both home pages.
        optional = (lang == "python esey" or name == SKILL or
                    (name in HOMES and body.startswith("def make_bread(")))
        if optional == esey:
            result.append((start, lang, body))
    return result


def run_examples(root: Path, selected=None, *, esey=False):
    files = pages(root)
    if selected:
        files = [root / name for name in selected]
        known = set(pages(root))
        for page in files:
            if page not in known:
                raise ValueError(f"Unknown documentation page: {page}")
    # The framework verifier executes the three guide blocks as one script.
    expected = {SKILL: 3, GUIDE: 3, BOOKSTORE: 1, **dict.fromkeys(HOMES, 3)} if esey else {}
    total, used = 0, 0
    for page in files:
        name = page.relative_to(root).as_posix()
        blocks = example_blocks(root, page, esey=esey)
        if name in expected and len(blocks) != expected.pop(name):
            raise ValueError(f"{name}: unexpected number of esey examples")
        if esey and name == GUIDE:
            continue
        if not blocks:
            if selected:
                raise ValueError(f"{name}: no examples")
            continue
        print(f"Running {name} ({len(blocks)} blocks)", flush=True)
        with TemporaryDirectory(prefix="ese-example-") as folder:
            work = Path(folder)
            script = work / (page.stem + ".py")
            source = ""
            for start, lang, body in blocks:
                if lang == "c":
                    if name != "ese/docs/compiler.md" or (work / "scale.c").exists():
                        raise ValueError(f"{name}:{start}: unknown C example")
                    (work / "scale.c").write_text(body, encoding="utf-8")
                else:
                    source += "\n" * (start - 1 - source.count("\n")) + body
            if esey and name in HOMES:
                source = bakery_example(root, blocks)
            script.write_text(source, encoding="utf-8")
            env = dict(os.environ, PYTHONUTF8="1", PYTHONNOUSERSITE="1")
            env.pop("PYTHONPATH", None)  # Use the ESE package installed by uv.
            env.pop("PYTHONOPTIMIZE", None)  # The examples check their results with assert.
            command = [sys.executable, "-I", "-X", "utf8", script]
            if esey and name == "README.md":
                command.append("--en")
            bookstore = esey and name == BOOKSTORE
            run = subprocess.run(command, cwd=work, env=env, check=True, text=True,
                                 encoding="utf-8", stdout=subprocess.PIPE if bookstore else None)
            if bookstore and run.stdout.splitlines() != ["5 0 5", "4 0 4"]:
                raise ValueError(f"{name}: unexpected sales, stock or receipts: {run.stdout!r}")
        total += len(blocks)
        used += 1
    if expected:
        raise ValueError("Missing esey pages: " + ", ".join(sorted(expected)))
    print(f"OK: {total} code blocks on {used} pages", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clean-export", action="store_true", help="check page coverage in a pristine export")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--sync-readme", action="store_true", help="refresh the inline Chinese README section")
    mode.add_argument("--links", action="store_true", help="check links and SVGs only")
    mode.add_argument("--examples", nargs="*", metavar="PAGE", help="run examples only, default all pages")
    mode.add_argument("--examples-esey", action="store_true", help="run optional Skill, bookstore and home examples")
    args = parser.parse_args()
    try:
        if args.sync_readme:
            check_readme(ROOT, sync=True)
            return
        if args.examples_esey:
            run_examples(ROOT, esey=True)
            return
        if args.examples is None:
            check_links(ROOT, clean_export=args.clean_export)
        if not args.links:
            run_examples(ROOT, args.examples)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
