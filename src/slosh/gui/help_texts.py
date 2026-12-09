"""Explanations shown by the ⓘ buttons of the Configuration page (no Qt).

Each entry has a one-line ``summary`` (tooltip) and an HTML ``body`` (the
panel opened by a click). ``body`` can be a function of the current choice,
so the panel highlights what is selected.
"""

from __future__ import annotations

from ..i18n import tr

from ..surface import CHANNELS

# channel -> (what it measures, typical use)
CHANNEL_USE = {
    "V": (tr("brightness, max(R, G, B)"),
          tr("<b>V_drop</b>: liquid darker than the background, e.g. amber water lit from behind "
          "(V12 default). Sensitive to reflections and shadows.")),
    "S": (tr("saturation (colour intensity)"), tr("<b>S_rise</b>: white light, coloured liquid.")),
    "RG": ("R − G", tr("<b>RG_rise</b>: magenta/purple liquid on a grey background.")),
    "M": (tr("R + B − 2G (magenta against green)"), tr("<b>M_rise</b>: magenta liquid on a cream background.")),
    "L": (tr("brightness with the BT.709 weights (0.21 R + 0.72 G + 0.07 B)"),
          tr("<b>L_drop</b>: any liquid darker than the background; smoother than V.")),
    "R": (tr("red channel only"), tr("<b>R_drop</b>: blue or green dyes (they absorb red).")),
    "G": (tr("green channel only"), tr("<b>G_drop</b>: red or magenta dyes.")),
    "B": (tr("blue channel only"), tr("<b>B_drop</b>: yellow or amber dyes (they absorb blue).")),
    "Lab_L": (tr("CIE L* lightness (as the eye sees it)"), tr("<b>Lab_L_drop</b>: like L, perceptually uniform.")),
    "Lab_a": (tr("CIE a*: red (+) / green (−)"), tr("<b>Lab_a_rise</b>: red or pink dye; <b>Lab_a_drop</b>: green dye.")),
    "Lab_b": (tr("CIE b*: yellow (+) / blue (−)"),
              tr("<b>Lab_b_rise</b>: yellow or amber dye; <b>Lab_b_drop</b>: blue dye. "
              "Hardly affected by the lighting level.")),
    "color": (tr("position between the air colour (0) and the liquid colour (1)"),
              tr("<b>color_rise</b>: any dye. Needs the two colours (measured by <i>slosh calibrate</i>).")),
}


def _filter_body(current: str | None = None) -> str:
    rows = []
    for ch in CHANNELS:
        what, use = CHANNEL_USE[ch]
        style = " style='background: rgba(80,140,255,0.22)'" if ch == current else ""
        rows.append(f"<tr{style}><td><b>{ch}</b></td><td>{what}</td><td>{use}</td></tr>")
    zero = " style='background: rgba(80,140,255,0.22)'" if current == "M_zero_cross" else ""
    rows.append(f"<tr{zero}><td><b>M zero</b></td><td>{tr('where R + B − 2G changes sign')}</td><td>"
                + tr("<b>M_zero_cross</b>: like M_rise, more robust with strong sloshing and run-up at the walls.")
                + "</td></tr>")
    return (
        tr("<p>The filter turns the image into <b>one number per pixel</b> (the <i>channel</i>). In each column the "
        "free surface is where that number changes the most going down, from the air into the liquid.</p>"
        "<table cellspacing='0' cellpadding='4' border='0'>"
        "<tr><th align='left'>Channel</th><th align='left'>Measures</th><th align='left'>Typical use</th></tr>")
        + "".join(rows) + tr("</table>"
        "<p><b>Which one?</b> Brightness filters (V, L, Lab_L) are simple but follow every reflection and shadow; "
        "colour filters (Lab_a, Lab_b, single channels, color) look at the dye and are steadier when the lighting "
        "is uneven. To compare: <code>slosh run cfg.toml --filter Lab_b_rise --freq 0960 --max-frames 300 "
        "--show-frames</code>.</p>"
        "<p>After changing the filter, calibrate again: <i>y_ref</i> is measured with it.</p>")
    )


def _decoder_body(current: str | None = None) -> str:
    def row(key, name, text):
        style = tr(" style='background: rgba(80,140,255,0.22)'") if key == current else ""
        return tr("<tr{style}><td><b>{name}</b></td><td>{text}</td></tr>").format(style=style, name=name, text=text)
    return (
        tr("<p>Cameras store colour as <b>YUV</b> (brightness + two colour differences). Turning it into RGB needs a "
        "<b>colour matrix</b>, and the matrix changes the colours every filter sees.</p>"
        "<table cellspacing='0' cellpadding='4' border='0'>")
        + row("opencv", "opencv", tr("OpenCV always uses the old <b>BT.601</b> matrix (SD television), whatever the "
                                  "file says. The IRPHE 4K videos are tagged BT.709, so saturated colours come out "
                                  "shifted by up to ~25 levels. Default only to keep older results comparable."))
        + row("auto", "auto", tr("Reads the matrix and the range from the file (PyAV). For the IRPHE videos: "
                              "<b>BT.709</b>, the same colours as MATLAB <i>VideoReader</i> — 95 % of the pixels "
                              "identical, 99.7 % within one level (OpenCV: 25 % and 56 %). "
                              "<b>Recommended.</b>"))
        + row("bt709", "bt709", tr("Forces BT.709 (HD/4K). For files without colour tags or with wrong ones."))
        + row("bt601", "bt601", tr("Forces BT.601 (SD). Same matrix as opencv, but with the conversion of slosh."))
        + tr("</table>"
        "<p><b>Measured on 4000/0960</b> (1801 frames, against MATLAB): CM-x RMS 0.177 → <b>0.112 mm</b>, crest "
        "RMS 0.19 → <b>0.06 %w</b>, and an isolated frame where the right amplitude jumped by 250 mm disappeared. "
        "The response values do not change beyond the error bars.</p>"
        "<p>Speed: auto only converts the two ROIs, so it is not slower than OpenCV (49 vs 62 ms per 4K frame). "
        "After changing the decoder, calibrate again.</p>")
    )


HELP: dict[str, dict] = {
    "filter": {
        "summary": tr("How the free surface is found: which channel of the image, and its direction"),
        "body": _filter_body,
    },
    "planner": {
        "summary": tr("f₁ of the tank, f = Ω f₁ for the hexapod; Ω as values and ranges start:step:end"),
        "body": (
            tr("<p><b>First sloshing mode</b> of a rectangular tank (Bäuerlein &amp; Avila 2021): "
               "ω₁² = (g π / L) tanh(π h / L), f₁ = ω₁ / 2π, with L the tank width, h the water depth and "
               "g = 9.81 m/s².</p>"
               "<p><b>Frequency of each run</b>: f = Ω f₁, rounded to 4 decimals in Hz (what the hexapod "
               "takes). <b>Ω set</b> = f rounded / f₁ is the Ω actually run.</p>"
               "<p><b>Ω of the runs</b>: single values and ranges <code>start:step:end</code> (end included), "
               "mixed, separated by spaces or ; — e.g. <code>0.90:0.01:0.94 0.945:0.0025:0.96 0.97 0.98 "
               "1.00</code> (denser around the resonance). A decimal comma alone (0,95) is read as 0.95.</p>"
               "<p><b>Video</b>: the name the video must have to be recognised, &lt;series&gt;_&lt;Ω × "
               "1000&gt;.mp4. It keeps Ω with 3 decimals: 0.9475 → 0948.</p>"
               "<p><b>Copy the frequencies</b>: one per line, for the software of the hexapod. "
               "<b>Copy the table</b> / <b>Save CSV…</b>: the whole table.</p>")),
    },
    "direction": {
        "summary": tr("Does the channel decrease (_drop) or increase (_rise) from the air into the liquid?"),
        "body": lambda _c=None: (
            tr("<p>Going down a column, from the air into the liquid, the channel either <b>decreases</b> "
            "(<code>_drop</code>) or <b>increases</b> (<code>_rise</code>). The surface is the strongest change in "
            "that direction.</p>"
            "<p>Examples: amber water darker than the background → <b>V_drop</b>; yellow dye → <b>Lab_b_rise</b> "
            "(b* grows with yellow) or <b>B_drop</b> (yellow absorbs blue); blue dye → <b>Lab_b_drop</b>.</p>"
            "<p>With the wrong direction no surface is found (the profile stays empty).</p>")),
    },
    "threshold": {
        "summary": tr("Smallest change of the channel accepted as the surface (default of the filter if unticked)"),
        "body": lambda _c=None: (
            tr("<p>The change of the channel (per pixel, after a 9-pixel moving average) must pass this value for a "
            "column to have a surface. Negative for <code>_drop</code>, positive for <code>_rise</code>.</p>"
            "<ul><li>Surface <b>lost</b> in some columns or frames → lower |threshold|.</li>"
            "<li><b>Noise</b> (reflections, bubbles) taken for the surface → raise |threshold|.</li></ul>"
            "<p>Defaults: V_drop −0.001, S_rise 0.005, RG_rise / M_rise 0.01 (V12 values); the other filters "
            "±0.002.</p>")),
    },
    "colors": {
        "summary": tr("Median colours of the liquid and of the air, for the color_rise filter"),
        "body": lambda _c=None: (
            tr("<p>The <b>color</b> channel measures where each pixel lies on the line from the air colour (0) to "
            "the liquid colour (1). It works with any dye, as long as the two colours differ.</p>"
            "<p><i>slosh calibrate</i> measures both on the rest frames (15–75 px above and below the surface) "
            "and prints them; <b>From calibration</b> copies them from calibration.json. Calibrate once with "
            "another filter that already works (e.g. V_drop) to get them.</p>")),
    },
    "search_window": {
        "summary": tr("Half-height (px) of the search around the surface of the previous frame"),
        "body": lambda _c=None: (
            tr("<p>In each frame the surface is searched only within ± this many pixels of where it was in the "
            "previous frame (in the first frame: around <i>y_ref</i>).</p>"
            "<p><b>Larger</b>: follows violent sloshing, but can jump to a reflection. <b>Smaller</b>: steadier, "
            "but can lose a fast wave. V12 value: 200.</p>")),
    },
    "y_max_search": {
        "summary": tr("Row of the surface ROI below which the surface is never searched (avoids the tank bottom)"),
        "body": lambda _c=None: (
            tr("<p>Rows of the surface ROI (counted from its top) beyond which nothing is searched. It keeps the "
            "detection away from the bottom of the tank, the dots and their reflections.</p>"
            "<p>If the surface \"dives\" to the bottom in some frequency, lower it for that frequency only "
            "(column <i>y_max_search</i> in the Runs table).</p>")),
    },
    "wall_margin": {
        "summary": tr("Columns ignored next to each wall (meniscus and wall reflections)"),
        "body": lambda _c=None: (
            tr("<p>The liquid climbs the walls (meniscus) and the walls reflect light, so the columns right next to "
            "them give a wrong surface. These columns are left out of the profile and of the centre of mass.</p>"
            "<p>Increase it when the profile is wrong next to the walls. V12 value: 2 px.</p>")),
    },
    "crest_exclude": {
        "summary": tr("Crest/trough of each frame: % of the columns left out at each end (V12: 1 %; 0 = max/min)"),
        "body": lambda _c=None: (
            tr("<p>In each frame the crest is the highest point of the surface (ζ above still water) and the trough "
            "the lowest. Instead of the plain maximum and minimum over the columns, slosh takes the percentiles "
            "<b>100 − p</b> and <b>p</b>: the p % most extreme columns at each end are left out.</p>"
            "<p>Why: one wrong column — run-up on the meniscus at the wall, a reflection, a column the spatial "
            "filter missed — would otherwise become the crest of that frame and show up as a spike in "
            "crests_troughs and in the crest/trough response. A real crest spans 30–50 columns, so with p = 1 "
            "(≈ 12 of ~1150 columns) the true peak is kept.</p>"
            "<ul><li><b>1 %</b>: V12 value.</li>"
            "<li><b>0 %</b>: plain max/min — sharper peaks, but sensitive to single wrong columns.</li>"
            "<li><b>Larger</b> (2–5 %): more robust with noisy walls, but lowers sharp crests slightly.</li></ul>"
            "<p>Only the crest/trough series and the crest/trough response change; the CM, the phase and the "
            "amplitude curves do not depend on it. A second, temporal filter (outliers over 5 frames, 3σ) is "
            "always applied to the crest/trough series afterwards.</p>")),
    },
    "dot_enhance": {
        "summary": tr("Image processing that makes the tracking dots stand out in low-contrast scenes"),
        "body": lambda _c=None: (
            tr("<p>The two dots on the tank are followed by template matching. When they are hard to see:</p>"
            "<ul><li><b>channel</b>: max(R, B) instead of the red channel alone (a dark dot stays dark in both, "
            "the amber liquid becomes brighter).</li>"
            "<li><b>tophat</b>: max(R, B), then a black top-hat with a 25-px disk — keeps small dark spots and "
            "removes the smooth background (uneven light, gradients).</li></ul>"
            "<p>Off by default (red channel). It must be the same as in the calibration: changing it means "
            "calibrating again.</p>")),
    },
    "decoder": {
        "summary": tr("YUV → RGB conversion of the video: auto = matrix of the file, the same colours as MATLAB"),
        "body": _decoder_body,
    },
    "read_mode": {
        "summary": tr("seek jumps straight to t start (fast); sequential decodes from the beginning (MATLAB parity)"),
        "body": lambda c=None: (
            tr("<p><b>seek</b>: jumps to the first frame of the time window. With windows starting at 40–90 s this "
            "avoids decoding 2 400–5 400 4K frames for nothing. <b>Recommended.</b></p>"
            "<p><b>sequential</b>: decodes every frame from the start of the file, as V12 does (MATLAB seeking "
            "was unreliable). Only for strict comparisons with MATLAB; the frames are the same.</p>")),
    },
    "error_type": {
        "summary": tr("Error bars: std (cycle-to-cycle spread) or sem (std / √cycles)"),
        "body": lambda _c=None: (
            tr("<p>Each value of the response curves is a mean over the oscillation cycles of the window.</p>"
            "<ul><li><b>std</b>: standard deviation between cycles — how much the motion varies (V12).</li>"
            "<li><b>sem</b>: standard error of the mean, std / √(number of cycles) — how precisely the mean "
            "is known. Smaller with longer windows.</li></ul>")),
    },
    "amplitude_method": {
        "summary": tr("How X̂, Ŷ and θ̂ are measured on the steady-state window"),
        "body": lambda c=None: (
            tr("<p>The CM (and the tank angle) oscillates on the steady-state window; its amplitude can be "
            "measured in three ways. For a pure sine they give the same value; they differ when the motion "
            "has harmonics (nonlinear sloshing) or noise.</p>")
            + _choice_table(c, [
                ("peaks", "peaks",
                 tr("Mean of the peaks and of the trough depths (semi-amplitudes), as V12. The error bar is the "
                 "spread of the peaks and troughs. Small secondary peaks of a harmonic count as peaks and pull "
                 "the mean down.")),
                ("rms", "rms",
                 tr("√2 × RMS of the signal around its mean: the amplitude of a sine with the same energy. Uses "
                 "every sample (less sensitive to noise than the peaks); harmonics count. Error bar: the same "
                 "over each forcing period.")),
                ("harmonic", "harmonic",
                 tr("Amplitude of the component at the forcing frequency (least-squares A cos ωt + B sin ωt, the "
                 "same fit as the phase lag): harmonics and noise are left out. Error bar: the same fit on "
                 "segments of two periods.")),
            ])
            + tr("<p>Crests and troughs keep one peak per cycle. Changing the method makes the processed videos "
            "out of date (they are processed again).</p>")),
    },
    "files": {
        "summary": tr("Optional outputs: the full profile η(x, t) and the .png figures"),
        "body": lambda _c=None: (
            tr("<p><b>profile η(x, t)</b>: the surface height at every x and every frame (eta_profile_&lt;f&gt;.dat, "
            "tens of MB per video). Needed for space-time plots; the CM and the response curves do not use it.</p>"
            "<p><b>figures</b>: the per-video and response .png figures (can be redrawn later with "
            "<code>slosh plot</code>).</p>")),
    },
    "tank_center": {
        "summary": tr("Origin of the horizontal CM: the mid-point of the two dots (V12) or of the two walls"),
        "body": lambda c=None: _choice_table(c, [
            ("dots", tr("between the dots"), tr("The mid-point of the two dots tracked on the tank, as in V12. Right "
                                         "when the dots are symmetric about the tank centre.")),
            ("walls", tr("between the walls"), tr("The mid-point of the two inner walls of the calibration. The walls "
                                           "are fixed to the dots, so it is the dot mid-point plus a constant "
                                           "shift (offset left + offset right) / 2. Use it when the dots are not "
                                           "known to be symmetric.")),
        ]) + (tr("<p>The tank is always <b>tracked with the dots</b> and the walls are always placed from them: this "
              "option only moves the origin of the horizontal CM (and the limit between the left and right wall "
              "amplitudes). The tank motion is the same.</p>"
              "<p>On 064_4000 the two mid-points are 4 px (1.7 mm) apart: with the dots, the CM of still water "
              "is about +1 mm instead of 0. X̂, Ŷ and the phase do not change (the mean of the CM is removed "
              "before), but the raw CM curves, the CM marker and the left/right amplitudes do.</p>"
              "<p>No new calibration is needed to switch.</p>")),
    },
    "scale_from": {
        "summary": tr("Where mm per pixel comes from: the tank width over the wall distance, the dots, or a fixed value"),
        "body": lambda c=None: _choice_table(c, [
            ("walls", "walls", tr("The inner width of the tank (<code>[tank] width_mm</code>) divided by the distance "
                               "between the two inner walls marked on the frame. Uses a length you know well and "
                               "the widest distance in the image, so a 1-px click error is ~0.1 %. "
                               "<b>Recommended, and the default.</b>")),
            ("dots", "dots", tr("<code>dots_distance_mm</code> (measured on the tank) divided by the distance between "
                             "the two dots at rest. Needs the real dot distance.")),
            ("fixed", "fixed", tr("The value typed in <code>px_to_mm</code> (V12 used 500 mm / 1160 px = 0.431034, "
                               "measured once and applied to every series). Only when chosen.")),
            ("auto", "auto", tr("Dots when <code>dots_distance_mm</code> is given, otherwise walls (V12 fell back "
                             "to the fixed value instead).")),
        ]) + tr("<p>The scale turns every length into mm (CM, crests, η). Changing it needs a new calibration.</p>"),
    },
    "still_water": {
        "summary": tr("Still-water row y_ref: detected on the free-decay video (recommended) or marked by hand"),
        "body": lambda c=None: _choice_table(c, [
            ("detected", "detected", tr("The surface is detected on the last frames of the free-decay video (liquid "
                                     "at rest) with <b>the same algorithm and filter as the processing</b>; y_ref is "
                                     "the median row. So ζ = 0 is exactly where the processing sees still water. "
                                     "<b>Recommended.</b>")),
            ("manual", tr("marked by hand"), tr("The row you click on the frame. Use it only when the detection at rest "
                                         "fails (no decay video, strong meniscus, reflections). A 1-px difference "
                                         "shifts every crest and trough by one pixel "
                                         "(≈ 0.43 mm on the IRPHE setup).")),
        ]) + tr("<p>y_ref is the zero of the elevation ζ and the reference of the vertical CM.</p>"),
    },
    "y_ref_mode": {
        "summary": tr("Still water as one row (flat, V12) or as the inclined line measured at rest (tilted)"),
        "body": lambda c=None: _choice_table(c, [
            ("flat", "flat", tr("One still-water row <code>y_ref</code> for every column, as in V12.")),
            ("tilted", "tilted", tr("Each column is measured from its own still-water row: a straight line fitted "
                                 "on the median rest profile of the calibration (free-decay video, liquid at "
                                 "rest). Calibrations made by slosh already contain that profile; MATLAB "
                                 "calibrations do not.")),
        ]) + (tr("<p>Why: the still surface is level, but in the image it can be an <b>inclined line</b> (camera "
              "perspective, lens). On the IRPHE 064_4000 setup it drops 17 px from one wall to the other, constant "
              "over the rest frames. With one row, the still water already shows a false crest of ≈ +4 mm at one "
              "wall and a false trough at the other, which goes into crests, troughs, wall amplitudes and η.</p>"
              "<p>The horizontal CM and the phase hardly change (a constant offset, removed with the mean). The "
              "vertical CM of still water stays 0.</p>")),
    },
    "temporal_check": {
        "summary": tr("How the detected profile is cleaned and when a frame is rejected as a jump"),
        "body": lambda c=None: _choice_table(c, [
            ("robust", "robust", tr("The filters run between the walls only and hold the end values (no "
                                 "extrapolation). A frame is a jump only when more than 5 % of the columns moved "
                                 "more than 300 px. A rejected profile is still accepted when the next frame "
                                 "agrees with it, and after 5 frames kept in a row. <b>Recommended.</b>")),
            ("v12", "v12", tr("Exactly V12: filters on the whole ROI with extrapolation at the ends; one column that "
                           "moved more than 300 px keeps the previous profile, and the next frames are compared "
                           "with that kept profile.")),
        ]) + (tr("<p>Why: next to a wall the detection often follows the meniscus or the reflection on the wall. "
              "In V12 the extrapolation then sends the last columns far below the surface (0955 of 064_4000: "
              "1150 px in a 1011-px ROI). The next frame differs by more than 300 px in that one column, the "
              "previous profile is kept, and since every later frame is compared with it, the surface stays "
              "frozen while the wave moves (30 frames, 0.5 s there): crest, trough and CM stop.</p>"
              "<p>Choose v12 only to reproduce MATLAB results exactly.</p>")),
    },
    "snap": {
        "summary": tr("Moves a click onto the dark centre of the dot or onto the strongest vertical edge of the wall"),
        "body": lambda _c=None: (
            tr("<p><b>Dots</b>: the darkest blob within 25 px of the click is found (the detector of the tracking) "
            "and the point moves to its centre, with sub-pixel precision. The template of the dot is cut around "
            "this point, so a centred click gives a centred template.</p>"
            "<p><b>Walls</b>: the point moves to the strongest change of brightness within 12 px of the click "
            "(averaged over 120 rows). Check the result zoomed in: with a thick glass wall the strongest edge may "
            "be the outer one.</p>"
            "<p>When nothing clear is found, the click is kept as it is.</p>")),
    },
}


def _choice_table(current, rows) -> str:
    out = "<table cellspacing='0' cellpadding='4' border='0'>"
    for key, name, text in rows:
        style = " style='background: rgba(80,140,255,0.22)'" if key == current else ""
        out += f"<tr{style}><td><b>{name}</b></td><td>{text}</td></tr>"
    return out + "</table>"


def summary(key: str) -> str:
    return HELP[key]["summary"]


def body(key: str, current=None) -> str:
    b = HELP[key]["body"]
    return b(current) if callable(b) else b
