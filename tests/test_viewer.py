"""Tests of the liquid mask used by the display window (no window is opened)."""

import numpy as np

from slosh.viewer import liquid_overlay


def test_overlay_paints_from_profile_to_y_max():
    img = np.zeros((10, 4, 3), np.uint8)
    profile = np.array([2.0, 5.4, np.nan, 9.6])
    out = liquid_overlay(img, profile, y_max=8, color=(200, 100, 0), alpha=0.5)
    painted = out[..., 0] > 0
    # column 0: rows 2..7 ; column 1: round(5.4)=5 -> 5..7
    assert painted[:, 0].tolist() == [False, False] + [True] * 6 + [False, False]
    assert painted[:, 1].tolist() == [False] * 5 + [True] * 3 + [False, False]
    # NaN profile paints nothing; a profile below y_max neither
    assert not painted[:, 2].any()
    assert not painted[:, 3].any()
    # alpha blend: 0.5*200 + 0.5*0
    assert out[3, 0, 0] == 100 and out[3, 0, 1] == 50


def test_overlay_does_not_modify_input():
    img = np.full((6, 3, 3), 40, np.uint8)
    liquid_overlay(img, np.zeros(3), y_max=6, color=(255, 0, 0))
    assert (img == 40).all()


def test_the_window_leans_the_lines_of_the_tank(monkeypatch):
    """Rotation analysis: the walls / centre lean by the angle of the tank, the centre at rest
    stays vertical, the line of the dots is drawn and the title gives θ."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from slosh.viewer import FrameViewer
    monkeypatch.setattr(plt, "pause", lambda *_: None)
    v = FrameViewer()
    try:
        tilt = np.radians(-5.0)                       # θ = +5°: counter-clockwise, the tops go left
        v.show(freq="0950", k=3, fps=30.0, roi_rgb=np.zeros((100, 200, 3), np.uint8), profile=np.full(200, np.nan),
               y_max=90, y_ref=50.0, mid=100.0, col_l=60, col_r=140, wall_l=30.0, wall_r=170.0, rest_center=100.0,
               dots_xy=[(40.0, 80.0), (160.0, 76.0)], cm_xy=(np.nan, np.nan), cm_mm=(0.0, 0.0),
               tilt=tilt, line_row=50.0, angle_deg=5.0, dots_line=True)
        a = v._a
        bottom, top = a["wall_l"].get_xdata()        # axes fractions: [bottom, top]
        lean = np.tan(np.radians(5.0))
        assert top == np.float64(30 + lean * (-0.5 - 50)) and bottom == np.float64(30 + lean * (99.5 - 50))
        assert list(a["rest_center"].get_xdata()) == [100.0, 100.0]
        xs, ys = a["dots_line"].get_data()
        assert ys[0] > ys[1]                          # the right dot is higher
        assert "θ = +5.00°" in v._title
    finally:
        v.close()
