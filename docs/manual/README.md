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

`figures/` holds screenshots of the interface (light theme). They were taken
from the running program with the 064_4000 videos; retake them after visible
changes to the interface.
