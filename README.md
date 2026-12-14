# <div align="center">🎻 PaperOrchestra for Claude</div>
<div align="center"><i>A Claude-powered fork of <a href="https://github.com/google-research/paper-orchestra">google-research/paper-orchestra</a></i></div>
<br>

Point this tool at the GitHub repository for your research and it drafts a LaTeX paper from it. Claude reads your code, configs and results, then writes down the research idea and an experimental log. A team of agents then turns those into a manuscript in your venue's template, with a literature review, citations, plots and diagrams.

This is a fork of **PaperOrchestra**, a multi-agent framework for automated AI research paper writing by Yiwen Song, Yale Song, Tomas Pfister and Jinsung Yoon (Google Cloud AI Research) ([paper](https://arxiv.org/abs/2604.05018)). The agent design, prompts, templates and evaluation scripts are theirs. This fork changes which model runs them and adds the repository step.

> **Not affiliated with Google or Anthropic.** This is an independent community fork. It is not an official product of either company and is not supported by the original authors.

<div align="center">
  <img src="assets/overview.png" alt="PaperOrchestra pipeline overview (from the original project)" width="90%"/>
</div>

## What this fork changes

| | Upstream PaperOrchestra | This fork |
|---|---|---|
| Default model | Gemini (`gemini-3.1-pro-preview`) | Claude (`claude-opus-5-5`) |
| Starting point | You write `idea.md` and `experimental_log.md` by hand | **`--github_repo`**: Claude drafts both from your code, or you write them by hand as before |
| Literature discovery | Gemini with Google Search grounding | Claude's server-side web search, then Semantic Scholar for metadata |
| Conceptual diagrams | Gemini image generation | Claude writes matplotlib drawing code (Claude doesn't generate images). A Gemini image model still works if you pass one |
| Other providers | Gemini, OpenAI | Unchanged: any model name that doesn't start with `claude-` still goes to Gemini or OpenAI |

## How it works

1. **Repository ingestion** (new): Claude clones your repo and reads the README, docs, configs, result files and source code. Nothing from the repo is installed or run. Claude then writes `idea_sparse.md`, `experimental_log.md` and a list of figures to reuse. Numbers come only from the repository; anything missing is marked `TODO(author)`.
2. **Outline agent**: plans the sections and figures for your venue's template.
3. **Literature agent**: searches the web for related work, checks each paper on Semantic Scholar and builds the `.bib` file.
4. **Section writing agent**: writes the LaTeX for each section.
5. **Plotting agent** (optional): generates plots and diagrams.
6. **Content refinement agent**: compiles the PDF, reviews the pages and revises.

## Installation

1. **Python environment** (Python 3.11 recommended):
   ```bash
   python -m venv .venv
   # Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Claude credentials**: sign in with `ant auth login` (Claude Console account), or put an API key in a `.env` file in the project root:
   ```env
   ANTHROPIC_API_KEY=your_anthropic_api_key

   # Optional: raises Semantic Scholar rate limits for the literature agent
   SEMANTIC_SCHOLAR_API_KEY=your_semantic_scholar_api_key

   # Optional Claude settings
   PAPER_ORCHESTRA_EFFORT=high          # low | medium | high | xhigh | max
   PAPER_ORCHESTRA_MAX_TOKENS=64000     # per-response output cap

   # Only needed if you pass a Gemini or OpenAI model name instead
   GEMINI_API_KEY=
   VERTEX_AI_PROJECT=
   VERTEX_AI_LOCATION=
   OPENAI_API_KEY=

   # Only for the Streamlit demo's "email me the result" option
   SMTP_EMAIL=
   SMTP_PASSWORD=
   ```

3. **LaTeX**: the PDF is built with `pdflatex` and `bibtex`, so install TeX Live or MiKTeX and make sure both are on your `PATH`.

## Usage

### From your GitHub repository (recommended)

Draft the raw materials first, check them, then write the paper:

```bash
# 1. Have Claude read the repo and draft the raw materials, then stop
python paper_writing_cli.py \
  --github_repo https://github.com/you/your-research-code \
  --author_notes notes.md \
  --latex_template_dir templates/iclr2025 \
  --output_dir ./paper_output_mypaper \
  --ingest_only true

# 2. Edit ./paper_output_mypaper/raw_materials/*.md and fill every TODO(author), then write the paper
python paper_writing_cli.py \
  --raw_materials_dir ./paper_output_mypaper/raw_materials \
  --latex_template_dir templates/iclr2025 \
  --output_dir ./paper_output_mypaper \
  --use_plotting true
```

To go from repository to PDF in one run, leave out `--ingest_only`. `--author_notes` takes a file or plain text: your target venue, the angle you want, which experiments matter and what to leave out. `--github_repo` also accepts a local folder, and `--repo_branch` picks a branch or tag. Private repositories work if your `git` can already clone them.

### From hand-written materials

As in upstream, put `idea_sparse.md`, `experimental_log.md` and an optional `figures/` folder in one directory:

```bash
python paper_writing_cli.py \
  --raw_materials_dir /path/to/raw_materials/ \
  --latex_template_dir templates/cvpr2025 \
  --output_dir ./paper_output_mypaper \
  --use_plotting true
```

[frontend/examples/cvpr_example.json](frontend/examples/cvpr_example.json) is a good model of what the two Markdown files should contain.

### Key arguments

* `--github_repo`: GitHub URL or local folder of your research code; Claude drafts the raw materials from it.
* `--author_notes`, `--repo_branch`, `--ingest_only`: options for `--github_repo` (see above).
* `--raw_materials_dir`: directory with `idea_sparse.md` and `experimental_log.md`. Required unless you use `--github_repo`.
* `--latex_template_dir`: (required) LaTeX template, such as `templates/cvpr2025` or `templates/iclr2025`. To add a venue, create a folder with its `template.tex` and a `guidelines.md` describing its rules.
* `--output_dir`: where the paper is written; a timestamped folder if omitted.
* `--use_plotting`: generate figures with the plotting agent (default `false`).
* `--writer_model_name`, `--reflection_model_name`, `--plotting_model_name`, `--image_model_name`: models for each role (default `claude-opus-5-5`; `claude-sonnet-5-5` is a cheaper option).
* `--research_cutoff`: only cite work published before this year-month, such as `2025-11`.

### Interactive demo

A Streamlit demo is in `frontend/`; see [frontend/README.md](frontend/README.md). Its model menu includes the Claude models.

## Before you submit

The output is a **draft**, not a finished paper. Before submitting:

- Check every citation: the literature agent picks papers automatically, and some may be weak or wrong.
- Check that every number in the paper matches your experiments, and that no `TODO(author)` is left.
- Check the venue's page limit and anonymity rules.
- Follow your venue's policy on disclosing AI-assisted writing.

The `autoraters/` scripts score citation and paper quality, which helps with a first pass.

## Project structure

* `methods/agents/`: the agents, including the new `repo_ingestion_agent.py`.
* `methods/`: the pipeline that runs the agents in order.
* `utils/claude_utils.py`: the Claude backend (new). `utils/gemini_utils.py` sends any `claude-*` model name here.
* `templates/`: LaTeX templates for target conferences.
* `autoraters/`: automated evaluation scripts.
* `frontend/`: the Streamlit demo.

## Credits and citation

All credit for PaperOrchestra's design goes to the original authors. If this work helps you, please cite their paper:

```bibtex
@article{song2026paperorchestra,
  title={PaperOrchestra: A Multi-Agent Framework for Automated AI Research Paper Writing},
  author={Song, Yiwen and Song, Yale and Pfister, Tomas and Yoon, Jinsung},
  journal={arXiv preprint arXiv:2604.05018},
  year={2026}
}
```

## License

Apache License 2.0, as in the original project; see [LICENSE](LICENSE). Files changed in this fork keep their original copyright notices.
