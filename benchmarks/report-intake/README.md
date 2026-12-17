# Report intake benchmarks

This companion to `nir/report-intake-snapshot` (96fe198) adds repeatable experiments without changing the app. The snapshot's handoff describes the earlier local setup. Use this directory for shared work.

## Run offline

From the repository root, activate a fresh backend Python environment and run

```sh
python -m pip install -r backend/requirements.txt
cd benchmarks/report-intake
python stages.py
python tables.py
python bench.py
```

No model calls, database, worker or API key are needed for these commands. The runners check SHA-256 hashes in `checksums.json` before using the fixtures.

- `stages.py` probes local processing of the same synthetic visit in English and Hebrew as text PDF, raster PDF and PNG. Repeat `--case` to select specific files.
- `tables.py` checks 30 field/layout combinations across ten PDFs against `coverage.json`. It fails on loss of covered evidence or a crop for either ambiguous parts case. The baseline records existing gaps. Ten dates and nine labor cases were covered. None of the eight positive parts cases had complete evidence. Inspect incomplete and fallback counts separately.
- `bench.py` times field locations and excerpts for a two-page report and its scan after two warmups. OCR depends on the host. On Windows, run `python local_lang.py` to probe local OCR language detection. Both Hebrew raster inputs were missed on the original host.
- For visual review, require readable line starts, labels and complete values. Keep headings and continuation text across pages, even as two excerpts. Check parts names, numbers and quantities together. Preserve the paired time columns. Word containment alone cannot establish visual quality.

The 18 pinned inputs are fictional. Both earlier comparison branches used the same scan bytes. To regenerate separately, run `python generate.py ../../../new-fixtures --font /path/to/bilingual.ttf` with an English/Hebrew TrueType font. The originals used Arial. Font choice, library versions and PDF resource names may change hashes. Compare rendered pages before replacing inputs.

## Optional live replay

Requires a signed-in Codex CLI with model access. This sends synthetic content to the model and uses quota. Choose a new directory outside the checkout for each run. Keep raw outputs local.

```sh
python stages.py --live-codex --model gpt-6.1-terra --effort default --output ../../../report-run-01
python summarize.py ../../../report-run-01
```

Use `--case en-text.pdf` for a single trial. Compare with `--model gpt-6-luna` and record the requested effort, CLI version, commit, host and repeat count. Default effort leaves the choice to the CLI. The eight expected values in the summary apply to the six matched inputs only. The separate fiction pair is for excerpt timing.

The bridge runs only in the benchmark process. Replay accepts translation in memory and uses the evaluation template. Timings exclude upload, queue delay, storage and user actions. Model calls are nested within stage times. Keep token counts by model and stage separate from wall time. Compare repeated runs on the same host and fixtures before drawing cost or performance conclusions.
