# slosh manual (LaTeX)

`slosh_manual.tex` — user and developer manual (English): installation,
conventions, calibration, configuration reference, interface, command line,
outputs, the processing pipeline with its equations, filters and decoders,
dot tracking, error bars, code architecture, parity with MATLAB, troubleshooting.

Compile (TeX Live or MiKTeX):

```
latexmk -pdf slosh_manual.tex
```

or `pdflatex slosh_manual.tex` twice (table of contents). On Overleaf, upload
this folder (the `.tex` and `figures/`).

**Keep the compiled `slosh_manual.pdf` in this folder**: the interface opens
it from Home (*Manual (PDF)*, *Manual*) and *Help → Manual* (F1). For a pip
install (wheel), copy it to `src/slosh/docs/slosh_manual.pdf` before
building; `$SLOSH_MANUAL` can also point to a copy elsewhere (see
`src/slosh/manual.py`).

`figures/` holds screenshots of the interface (light theme). They were taken
from the running program with the 064_4000 videos; retake them after visible
changes to the interface.
