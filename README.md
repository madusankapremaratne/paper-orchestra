# <div align="center">🎻 PaperOrchestra: A Multi-Agent Framework for Automated AI Research Paper Writing</div>
<div align="center">Yiwen Song<sup>1</sup>, Yale Song<sup>1</sup>, Tomas Pfister<sup>1</sup>, and Jinsung Yoon<sup>1</sup></div>
<div align="center"><sup>1</sup>Google Cloud AI Research</div>
<br><br>

PaperOrchestra is a multi-agent framework for automated AI research paper writing. It flexibly transforms unconstrained pre-writing materials (ideas and experimental logs) into submission-ready LaTeX manuscripts, including comprehensive literature synthesis and generated visuals, such as plots and conceptual diagrams.

Acting like an orchestrated team of specialized agents, it handles outline generation, literature review, section writing, content refinement, and plotting to close the gap between raw research materials and submission ready papers.

<div align="center">
  <img src="assets/overview.png" alt="PaperOrchestra Overview" width="90%"/>
</div>

## Key Features

- **Multi-Agent Pipeline**: Orchestrates specialized agents (Outline, Literature Review, Section Writing, Content Refinement, Plotting) for end-to-end paper generation.
- **Comprehensive Literature Synthesis**: Automatically searches, prioritizes, and integrates relevant literature into the manuscript.
- **Visuals Generation**: Generates plots and supports the inclusion of conceptual diagrams.
- **LaTeX Automation**: Produces submission-ready LaTeX manuscripts adhering to target conference templates.

## Installation

1.  **Environment Setup**: The project relies on a Conda environment named `paper_orchestra`. You can set up a similar environment with Python 3.11 and install the required dependencies.
    ```bash
    conda create -n paper_orchestra python=3.11
    conda activate paper_orchestra
    pip install -r requirements.txt
    ```

2.  **Credentials**: PaperOrchestra runs on Claude (`claude-opus-5-5`) by default. Sign in with `ant auth login` (Claude Console account), or put an API key in a `.env` file in the project root:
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

    # if you want to run demo and send emails to yourself at the end, set these 2 fields as well
    SMTP_EMAIL=your_email
    SMTP_PASSWORD=your_password
    ```

3.  **LaTeX**: the final PDF is built with `pdflatex` and `bibtex`, so install TeX Live or MiKTeX and make sure both are on your `PATH`.

### How Claude is used

| Step | Claude feature |
|---|---|
| Outline, section writing, refinement | Messages API, adaptive thinking, `effort` from `PAPER_ORCHESTRA_EFFORT` |
| Literature discovery | Server-side web search tool (replaces Google Search grounding), then Semantic Scholar for metadata |
| Reviewing compiled pages and figures | Image and PDF input |
| Plots | Claude writes matplotlib code, run locally |
| Conceptual diagrams | Claude writes matplotlib drawing code (Claude does not generate images); pass a Gemini image model to `--image_model_name` to use image generation instead |

Any model name starting with `claude-` goes to Claude; Gemini and OpenAI names still work as before.

## Dataset

The dataset used for paper generation is **not included** in this code repository. It will be released separately at a later date.
Once available, you should download the dataset and place it under the `datasets/` directory.

## Usage

You can run the paper generation pipeline using the provided bash script or directly via the Python CLI.

### From a GitHub repository (Claude does the heavy lifting)

Point the CLI at your research code. Claude clones it (read-only, nothing in it is run), reads the README, docs, configs, result files and source, and writes `idea_sparse.md`, `experimental_log.md` and a figure list into `<output_dir>/raw_materials/`. Numbers come only from the repository; anything missing is marked `TODO(author)`.

Recommended: draft the materials first, check them, then write the paper.
```bash
# 1. Draft raw materials from the repo and stop
python paper_writing_cli.py \
  --github_repo https://github.com/you/your-research-code \
  --author_notes notes.md \
  --latex_template_dir templates/iclr2025 \
  --output_dir ./paper_output_mypaper \
  --ingest_only true

# 2. Edit ./paper_output_mypaper/raw_materials/*.md (fill every TODO(author)), then write the paper
python paper_writing_cli.py \
  --raw_materials_dir ./paper_output_mypaper/raw_materials \
  --latex_template_dir templates/iclr2025 \
  --output_dir ./paper_output_mypaper \
  --use_plotting true
```
Leave out `--ingest_only` to go from repository to PDF in one run. `--author_notes` takes a file or plain text (target venue, the angle you want, which experiments matter). `--github_repo` also accepts a local folder, and `--repo_branch` picks a branch or tag.

### Using the Bash Script
```bash
./paper_writing_cli.sh
```

### Using the Python CLI directly
```bash
python paper_writing_cli.py \
  --raw_materials_dir /path_to_your_raw_materials/ \
  --latex_template_dir /path_to_your_latex_template/ \
  --output_dir /path_to_your_output_folder/ \
  --use_plotting true
```

### Key Arguments
*   `--raw_materials_dir`: Directory containing the raw materials (e.g., idea and experimental log). Required unless you use `--github_repo`.
*   `--github_repo`: GitHub URL or local folder of your research code; Claude drafts the raw materials from it.
*   `--author_notes`, `--repo_branch`, `--ingest_only`: options for `--github_repo` (see above).
*   `--latex_template_dir`: (Required) Directory containing the LaTeX template (e.g., `templates/cvpr2025`).
*   `--output_dir`: Directory to output the generated paper. If not specified, an automatic folder with a timestamp is created.
*   `--use_plotting`: Enable the plotting agent workflow to generate figures from code (Default: `False`).
*   `--writer_model_name`: LLM for writer and literature agents (default `claude-opus-5-5`).
*   `--reflection_model_name`: LLM for reflection agents (default `claude-opus-5-5`).

### Interactive Demo

We provide an interactive Streamlit demo for the paper generation pipeline. For instructions on how to run and use it, please refer to the [README.md](frontend/README.md) in the `frontend` directory.

## Project Structure

*   `autoraters/`: Contains scripts for automated evaluation.
*   `methods/`: Core logic for agents and pipeline execution.
*   `templates/`: LaTeX templates for target conferences, you can add your own template by creating a new subfolder under this directory.
*   `utils/`: Utility functions for API calls, PDF handling, etc.

## Citation

If you find this repo or our paper helpful, please cite it as follows:

```bibtex
@article{song2026paperorchestra,
  title={PaperOrchestra: A Multi-Agent Framework for Automated AI Research Paper Writing},
  author={Song, Yiwen and Song, Yale and Pfister, Tomas and Yoon, Jinsung},
  journal={arXiv preprint arXiv:2604.05018},
  year={2026}
}
```

# Disclaimer

This is not an officially supported Google product.
