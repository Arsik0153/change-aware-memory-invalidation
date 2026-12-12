# Thesis Research 1 intermediate report

`report.pdf` is the standalone six-page English report, including references. Only this PDF is intended for submission; the source and evidence files are optional working materials, not required attachments. `report.tex` is its editable LaTeX source. The author name and original proposal title follow the earlier project report. The descriptive working title does not amend the registered thesis topic.

The layout uses the LaTeX `article` class, A4 paper, 11 pt body text, 25 mm margins, a Times-compatible Nimbus Roman font, numbered sections and equations, booktabs tables, an embedded vector figure, and linked references. All PDF fonts are embedded. This is a general academic report layout, not a claimed university template.

## Rebuild the PDF

With TeX Live installed, run these commands from this directory:

```sh
pdflatex -interaction=nonstopmode -halt-on-error report.tex
pdflatex -interaction=nonstopmode -halt-on-error report.tex
```

The included figure PDF permits compilation without Python. To regenerate the figure and numeric verification, use Python 3 with matplotlib:

```sh
python3 build_figures.py
```

In the original project checkout, the existing `.venv/bin/python` has matplotlib. No product files or experimental runs were changed to create this report.

## Evidence and checks

`evidence/SOURCES.md` maps claims to results, code, literature, and frozen protocols. Bundled JSON receipts and TSV data support recomputation without access to the project. SHA-256 input hashes are in `evidence/source-manifest.json`. Figure values are also in `evidence/paired-task-results.csv`.

`evidence/verification.json` records recomputed arithmetic. `evidence/raw-usage-verification.json` records checks against the 20 original ten-task message logs. Those full logs are not bundled. The report preserves the grader correction, failed consistency criterion, repository sensitivity, and absence of an established general advantage.

The final PDF was checked for six pages, embedded fonts, unresolved references, text overflow, and visual layout on all six pages. Local page previews are omitted.
