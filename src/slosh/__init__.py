"""slosh — liquid sloshing analysis with computer vision.

Python port of the COD_IRPHE_V12.m MATLAB code. Index convention: the WHOLE
package uses 0-based indices (Python/NumPy standard). Values coming from
MATLAB (calibration .mat files, ROIs in the config) are converted on input —
see ``slosh.calibration`` and ``slosh.config``.
"""

__version__ = "0.1.0.dev0"
