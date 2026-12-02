# UI2Motion

**Token-grounded UI visual profile & motion choreography compiler for React + TypeScript**, powered by **UI2Motion-7B** (`Qwen/Qwen2.5-Coder-7B-Instruct` 4-bit QLoRA).

UI2Motion inspects your repository's design tokens, Tailwind configuration, and installed animation runtime, slices target React components via Tree-sitter AST, compiles structured visual & choreography plans with a fine-tuned 7B local model, and verifies every generated patch against TypeScript (`tsc --noEmit`), copy-integrity, and accessibility gates before applying.

- **Model Weights (GGUF):** [`nihalmotukuri/UI2Motion-7B-GGUF`](https://huggingface.co/nihalmotukuri/UI2Motion-7B-GGUF)
- **Source & CLI:** [`nihalmotukuri/UI2Motion`](https://github.com/nihalmotukuri/UI2Motion)

---

## Architecture

```text
Target TSX File + Repo Root
        │
        ▼
┌───────────────────────────────┐
│ 1. Repo Grounding (extractor) │  Extracts CSS variables (:root / @theme),
└───────────────┬───────────────┘  Tailwind tokens, motion runtime & tsc path
                ▼
┌───────────────────────────────┐
│ 2. AST Slicer (Tree-sitter)   │  Isolates target component + prop interfaces;
└───────────────┬───────────────┘  auto-chunks multi-section JSX trees (>120 LOC)
                ▼
┌───────────────────────────────┐
│ 3. Local Compiler (Ollama)    │  UI2Motion-7B generates structured JSON:
└───────────────┬───────────────┘  visual_plan + motion_plan + patched_tsx
                ▼
┌───────────────────────────────┐
│ 4. Deterministic Verifier     │  Auto-sanitizes <Link> wrappers, LazyMotion m.*,
└───────────────┬───────────────┘  ease tuples, copy fidelity & tsc --noEmit
                ▼
      Verified TSX Diff / Apply
```

---

## Key Capabilities

- **Automatic Repo Grounding:** Detects installed runtimes (`motion/react`, `framer-motion`, `gsap`, or `css-only`), extracts CSS custom properties and Tailwind theme tokens, and locates `tsc` automatically.
- **Tree-Sitter AST Slicing & Auto-Chunking:** Isolates target React components, imports, and TypeScript interfaces, unwraps single-child wrappers (`LazyMotion`, `MotionConfig`), and automatically chunks components exceeding 120 lines into sequential JSX sections so local 7B inference never overflows context or truncates JSON.
- **Deterministic Quality & A11y Gate:**
  - Enforces `useReducedMotion()` / `prefersReducedMotion` fallbacks across every animated element.
  - Preserves 100% of user-facing copy, links, handlers, and TypeScript prop contracts.
  - Prevents layout-breaking gesture props on `react-router` `<Link>` elements and aligns `<motion.*>` vs `<m.*>` tags under `<LazyMotion>`.
  - Validates merged files with `tsc --noEmit` and triggers an automated self-refinement retry if any compiler or AST check fails.

---

## Setup & Installation

### 1. Pull & Register the Model in Ollama

```bash
huggingface-cli download nihalmotukuri/UI2Motion-7B-GGUF --local-dir ./ui2motion-7b
cd ui2motion-7b
ollama create ui2motion-7b -f Modelfile
```

### 2. Install the CLI

```bash
git clone https://github.com/nihalmotukuri/UI2Motion.git
cd UI2Motion
uv sync
```

---

## CLI Usage

### Inspect Repository Design Tokens & Runtime

```bash
uv run ui2motion inspect --repo /path/to/react-app
```

### Upgrade a React/TSX Component

```bash
uv run ui2motion upgrade /path/to/react-app/src/components/Hero.tsx \
  --repo /path/to/react-app \
  --model ui2motion-7b \
  --intent "Add staggered scroll-reveal entrance animations, subtle hover elevation, and reducedMotion support"
```

#### Useful Flags
- `--mode [full_upgrade|style_only|motion_only]` — Restrict upgrades to visual surfaces, motion choreography, or both (default: `full_upgrade`).
- `--section <N>` — Target a specific top-level JSX section index inside a large page component.
- `--component <Name>` — Target a specific PascalCase component when a file exports multiple components.
- `--yes` / `-y` — Apply the verified diff automatically without an interactive confirmation prompt.

---

## Project Structure

```text
UI2Motion/
├── src/ui2motion/
│   ├── cli.py          # Typer CLI entrypoint, auto-chunking & refinement loop
│   ├── client.py       # Ollama structured-output JSON compiler client
│   ├── extractor.py    # Repo CSS variable, Tailwind & motion runtime scanner
│   ├── schema.py       # Pydantic schemas for visual_plan, motion_plan & output
│   ├── slicer.py       # Tree-sitter TSX slicer, section splitter & import merger
│   └── verifier.py     # AST safety sanitizer, copy gate & tsc --noEmit runner
├── dataset/            # Synthetic & harvested React/motion training data pipeline
├── training/           # Unsloth 4-bit QLoRA fine-tuning script
└── tests/              # Pytest regression suite for verifier & sanitizer rules
```

---

## Running Tests

```bash
PYTHONPATH=src uv run --with pytest python -m pytest -v
```

---

## License

Apache-2.0Apache-2.0
