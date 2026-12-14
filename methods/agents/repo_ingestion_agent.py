"""Turns a research code repository into PaperOrchestra's raw materials.

Given a GitHub URL (or a local folder), this agent:
  1. clones the repository (shallow) into ``<output_dir>/source_repo``,
  2. collects the files that describe the research: README and docs, configs,
     result tables and logs, and the main source files, within a size budget,
  3. asks Claude to write ``idea_sparse.md`` and ``experimental_log.md`` from
     them, using only numbers that appear in the repository,
  4. copies the figures Claude picks into ``raw_materials/figures``.

The repository is only read: nothing in it is installed or executed.
"""

import base64
import json
import os
import os.path as osp
import re
import shutil
import subprocess
from typing import Optional

from utils.claude_utils import DEFAULT_CLAUDE_MODEL, call_claude_with_contents

# Rough character budget for repository text sent to Claude (~4 chars/token).
DEFAULT_CHAR_BUDGET = 600_000
MAX_FILE_CHARS = 60_000
MAX_FIGURES_ATTACHED = 12
MAX_FIGURE_BYTES = 4 * 1024 * 1024

SKIP_DIRS = {
    ".git", ".github", "node_modules", "__pycache__", ".venv", "venv", "env",
    ".idea", ".vscode", "dist", "build", ".mypy_cache", ".pytest_cache",
    "site-packages", ".ipynb_checkpoints", "wandb", ".tox",
}
DOC_EXTS = {".md", ".rst", ".txt", ".tex"}
RESULT_EXTS = {".csv", ".tsv", ".json", ".jsonl", ".log", ".out", ".yaml", ".yml", ".toml"}
CODE_EXTS = {".py", ".ipynb", ".sh", ".r", ".jl", ".m", ".cpp", ".cu", ".js", ".ts"}
FIGURE_EXTS = {".png", ".jpg", ".jpeg", ".pdf"}
RESULT_HINTS = ("result", "eval", "metric", "log", "experiment", "ablation", "benchmark", "output", "table")
FIGURE_HINTS = ("fig", "plot", "chart", "diagram", "image", "asset", "result")

SYSTEM_PROMPT = """You are a meticulous research assistant preparing the raw materials for an academic paper from a research code repository.

You write two Markdown documents:

1. idea_sparse.md: the research idea, written as the authors would describe it before writing the paper. Sections: "## Problem Statement", "## Core Hypothesis", "## Proposed Methodology" (the actual method as implemented in the code: architecture, losses, algorithms, key equations in LaTeX math), and "## Expected Contribution".

2. experimental_log.md: a factual lab notebook. Sections: "## 1. Experimental Setup" (datasets and splits, metrics, baselines, implementation details and hyperparameters, hardware) and "## 2. Raw Numeric Data" (every result as Markdown tables, main results and ablations), then "## 3. Qualitative Observations" if the repository supports any.

Hard rules:
- Use ONLY facts found in the repository files or the author's notes. Never invent numbers, datasets, baselines, hyperparameters, or claims.
- Copy numbers exactly as they appear. If a value the paper would need is missing, write "TODO(author): ..." in its place so the author can fill it in.
- Prefer final/best runs over debugging runs, and say which file each table came from.
- Do not mention the repository, file paths, or GitHub inside idea_sparse.md; describe the research itself.

Reply with exactly these three tagged sections and nothing else:
<idea_md>
...markdown...
</idea_md>
<experimental_log_md>
...markdown...
</experimental_log_md>
<figures>
[{"path": "relative/path/in/repo.png", "caption": "what the figure shows, one or two sentences"}]
</figures>
In <figures>, list only existing figure files from the repository that belong in the paper (an empty list is fine)."""


def _is_url(source: str) -> bool:
    return bool(re.match(r"^(https?://|git@)", source))


def clone_repo(source: str, dest_dir: str, branch: Optional[str] = None) -> str:
    """Shallow-clones a Git URL into dest_dir, or returns a local path as is."""
    if not _is_url(source):
        if not osp.isdir(source):
            raise FileNotFoundError(f"Repository folder '{source}' does not exist.")
        return osp.abspath(source)

    if osp.exists(dest_dir):
        shutil.rmtree(dest_dir)
    # core.symlinks=false: links in the repo become plain files, so they can't
    # point at files elsewhere on this machine.
    cmd = ["git", "-c", "core.symlinks=false", "clone", "--depth", "1"]
    if branch:
        cmd += ["--branch", branch]
    cmd += ["--", source, dest_dir]
    print(f" >> Cloning {source} ...")
    # Hooks and LFS smudge filters are not run, so cloning executes nothing from the repo.
    env = dict(os.environ, GIT_LFS_SKIP_SMUDGE="1", GIT_TERMINAL_PROMPT="0")
    subprocess.run(cmd, check=True, env=env, timeout=600)
    return dest_dir


def _read_text(path: str) -> Optional[str]:
    try:
        if path.lower().endswith(".ipynb"):
            with open(path, encoding="utf-8") as f:
                nb = json.load(f)
            cells = []
            for cell in nb.get("cells", []):
                src = "".join(cell.get("source", []))
                cells.append(src)
                if cell.get("cell_type") == "code":
                    for out in cell.get("outputs", []):
                        text = out.get("text") or out.get("data", {}).get("text/plain")
                        if text:
                            cells.append("# output:\n" + "".join(text))
            return "\n\n".join(cells)
        with open(path, encoding="utf-8") as f:
            return f.read()
    except (UnicodeDecodeError, json.JSONDecodeError, OSError):
        return None


def _priority(rel_path: str) -> Optional[int]:
    """Lower is more important; None means skip."""
    low = rel_path.lower().replace("\\", "/")
    name = osp.basename(low)
    ext = osp.splitext(low)[1]
    depth = low.count("/")
    if name.startswith("readme"):
        return 0 + depth
    if ext in DOC_EXTS and name not in {"license.txt", "requirements.txt"}:
        return 10 + depth
    if ext in RESULT_EXTS and any(h in low for h in RESULT_HINTS):
        return 20 + depth
    if ext in {".yaml", ".yml", ".toml"} or "config" in low:
        return 30 + depth
    if ext in CODE_EXTS and "test" not in low:
        return 40 + depth
    if ext in RESULT_EXTS:
        return 50 + depth
    return None


def collect_repo_files(repo_dir: str, char_budget: int = DEFAULT_CHAR_BUDGET):
    """Returns (text_files, figure_paths) chosen within the character budget."""
    candidates, figures = [], []
    for root, dirs, files in os.walk(repo_dir):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        for fname in sorted(files):
            full = osp.join(root, fname)
            if osp.islink(full):
                continue
            rel = osp.relpath(full, repo_dir).replace("\\", "/")
            ext = osp.splitext(fname)[1].lower()
            if ext in FIGURE_EXTS:
                figures.append(rel)
                continue
            prio = _priority(rel)
            if prio is not None:
                candidates.append((prio, rel))

    chosen, used = [], 0
    for _, rel in sorted(candidates):
        text = _read_text(osp.join(repo_dir, rel))
        if not text or not text.strip():
            continue
        if len(text) > MAX_FILE_CHARS:
            text = text[:MAX_FILE_CHARS] + f"\n\n[... file truncated at {MAX_FILE_CHARS} characters ...]"
        if used + len(text) > char_budget:
            continue
        chosen.append((rel, text))
        used += len(text)

    def fig_rank(rel):
        low = rel.lower()
        return (0 if any(h in low for h in FIGURE_HINTS) else 1, low.count("/"), low)

    figures.sort(key=fig_rank)
    return chosen, figures


def _tag(text: str, tag: str) -> Optional[str]:
    m = re.search(rf"<{tag}>\s*(.*?)\s*</{tag}>", text, re.DOTALL)
    return m.group(1).strip() if m else None


def _parse_response(text: str):
    idea, log, figs = _tag(text, "idea_md"), _tag(text, "experimental_log_md"), _tag(text, "figures")
    if not idea or not log:
        return None
    try:
        figures = json.loads(figs) if figs else []
    except json.JSONDecodeError:
        figures = []
    return {"idea": idea, "log": log, "figures": figures if isinstance(figures, list) else []}


class RepoIngestionAgent:
    def __init__(self, model_name: str = DEFAULT_CLAUDE_MODEL, char_budget: int = DEFAULT_CHAR_BUDGET):
        self.model_name = model_name
        self.char_budget = char_budget

    def run(
        self,
        source: str,
        raw_materials_dir: str,
        work_dir: str,
        branch: Optional[str] = None,
        author_notes: Optional[str] = None,
        idea_filename: str = "idea_sparse.md",
        experimental_log_filename: str = "experimental_log.md",
    ) -> str:
        repo_dir = clone_repo(source, osp.join(work_dir, "source_repo"), branch)
        text_files, figure_paths = collect_repo_files(repo_dir, self.char_budget)
        if not text_files:
            raise ValueError(f"No readable text files found in '{source}'.")
        print(f" >> Sending {len(text_files)} files and up to {MAX_FIGURES_ATTACHED} figures to {self.model_name}")

        contents = []
        tree = "\n".join(rel for rel, _ in text_files) + "\n" + "\n".join(figure_paths)
        contents.append(f"Repository file list (selected):\n{tree}")
        for rel, text in text_files:
            contents.append(f'<file path="{rel}">\n{text}\n</file>')

        attached = 0
        for rel in figure_paths:
            if attached >= MAX_FIGURES_ATTACHED:
                break
            full = osp.join(repo_dir, rel)
            if osp.getsize(full) > MAX_FIGURE_BYTES or rel.lower().endswith(".pdf"):
                continue
            ext = osp.splitext(rel)[1].lower()
            mime = "image/png" if ext == ".png" else "image/jpeg"
            with open(full, "rb") as f:
                data = f.read()
            contents.append(f"Figure file: {rel}")
            contents.append({
                "type": "image",
                "source": {"type": "base64", "media_type": mime,
                           "data": base64.standard_b64encode(data).decode("utf-8")},
            })
            attached += 1

        if author_notes:
            contents.append(f"Author's notes about the paper they want (follow these):\n{author_notes}")
        contents.append("Write idea_sparse.md, experimental_log.md and the figure list now.")

        response = call_claude_with_contents(
            contents=contents,
            model_name=self.model_name,
            generation_configs={"system_instruction": SYSTEM_PROMPT},
            result_parsing_func=_parse_response,
            max_retries=3,
        )
        result = response["parsed_response"]

        os.makedirs(raw_materials_dir, exist_ok=True)
        with open(osp.join(raw_materials_dir, idea_filename), "w", encoding="utf-8") as f:
            f.write(result["idea"])
        with open(osp.join(raw_materials_dir, experimental_log_filename), "w", encoding="utf-8") as f:
            f.write(result["log"])

        figures_dir = osp.join(raw_materials_dir, "figures")
        known = set(figure_paths)
        copied = []
        for fig in result["figures"]:
            rel = str(fig.get("path", "")).replace("\\", "/").lstrip("/") if isinstance(fig, dict) else ""
            if rel not in known:
                continue
            os.makedirs(figures_dir, exist_ok=True)
            dest_name = re.sub(r"\.jpeg$", ".jpg", rel.replace("/", "_"), flags=re.IGNORECASE)
            shutil.copy(osp.join(repo_dir, rel), osp.join(figures_dir, dest_name))
            copied.append({"name": dest_name, "caption": fig.get("caption", ""), "source": rel})
        if copied:
            # Same info.json format the section writing agent reads.
            with open(osp.join(figures_dir, "info.json"), "w", encoding="utf-8") as f:
                json.dump(copied, f, indent=2)

        todo_count = (result["idea"] + result["log"]).count("TODO(author)")
        print(f" >> Raw materials written to {raw_materials_dir} ({len(copied)} figures copied).")
        if todo_count:
            print(f" >> {todo_count} TODO(author) gaps need your input before the paper is trustworthy.")
        return raw_materials_dir
