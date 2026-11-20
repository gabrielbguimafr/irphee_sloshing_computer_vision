"""Video decoders (YUV -> RGB matrices, seeking, regions) and surface filters."""

import numpy as np
import pytest

from slosh.config import load_config
from slosh.surface import (
    CHANNELS,
    MODES,
    SurfaceParams,
    describe_mode,
    detect_surface,
    detection_channel,
    parse_mode,
)
from slosh.video import MATRICES, Region, VideoSource, YuvToRgb

av = pytest.importorskip("av")


# ---------------------------------------------------------------- colour matrices
def _reference(y, u, v, kr, kb):
    """Textbook limited-range Y'CbCr -> R'G'B' (float, no rounding)."""
    kg = 1 - kr - kb
    Y = (y - 16) * 255 / 219
    U, V = (u - 128) * 255 / 224, (v - 128) * 255 / 224
    return np.stack([Y + 2 * (1 - kr) * V,
                     Y - 2 * kb * (1 - kb) / kg * U - 2 * kr * (1 - kr) / kg * V,
                     Y + 2 * (1 - kb) * U], -1)


@pytest.mark.parametrize("matrix", ["bt709", "bt601"])
def test_yuv_to_rgb_matches_the_standard(matrix):
    rng = np.random.default_rng(1)
    y = rng.integers(16, 236, (8, 10), dtype=np.uint8)
    u = rng.integers(16, 241, (4, 5), dtype=np.uint8)
    v = rng.integers(16, 241, (4, 5), dtype=np.uint8)
    bgr = YuvToRgb(matrix)(y, u, v, 2, 2)
    up = lambda c: np.repeat(np.repeat(c.astype(float), 2, 0), 2, 1)  # noqa: E731
    ref = np.clip(np.rint(_reference(y.astype(float), up(u), up(v), *MATRICES[matrix])), 0, 255)
    assert np.array_equal(bgr[..., ::-1], ref.astype(np.uint8))


def test_white_black_and_grey_are_the_same_in_every_matrix():
    for m in MATRICES:
        c = YuvToRgb(m)
        out = c(np.array([[16, 235, 126]], np.uint8), np.full((1, 2), 128, np.uint8),
                np.full((1, 2), 128, np.uint8), 1, 2)
        assert out[0, :, 0].tolist() == [0, 255, 128]


def test_chroma_offset_of_an_odd_region():
    """A region starting on an odd pixel uses the right chroma sample."""
    y = np.full((4, 6), 126, np.uint8)
    u = np.array([[128, 128, 128], [128, 128, 128]], np.uint8)
    v = np.array([[128, 200, 128], [128, 128, 128]], np.uint8)       # red-ish at chroma col 1 = px 2–3
    full = YuvToRgb("bt709")(y, u, v, 2, 2)
    part = YuvToRgb("bt709")(y[1:3, 3:5], u[0:2, 1:3], v[0:2, 1:3], 2, 2, oy=1, ox=1)
    assert np.array_equal(part, full[1:3, 3:5])


# ---------------------------------------------------------------- a real (tiny) video
N_FRAMES, H, W, FPS = 40, 64, 96, 30


@pytest.fixture(scope="module")
def video(tmp_path_factory):
    """MPEG-4 video whose frame k (1-based) has grey level 5·k, plus a red square."""
    path = tmp_path_factory.mktemp("vid") / "test_1000d.mp4"
    with av.open(str(path), "w") as c:
        s = c.add_stream("mpeg4", rate=FPS)
        s.width, s.height, s.pix_fmt = W, H, "yuv420p"
        s.codec_context.gop_size = 8            # several keyframes: seeking is exercised
        s.codec_context.bit_rate = 4_000_000
        for k in range(1, N_FRAMES + 1):
            img = np.full((H, W, 3), 5 * k, np.uint8)
            img[10:30, 20:40] = (200, 30, 30)
            for p in s.encode(av.VideoFrame.from_ndarray(img, format="rgb24")):
                c.mux(p)
        for p in s.encode():
            c.mux(p)
    return path


@pytest.mark.parametrize("decoder", ["opencv", "auto", "bt601", "bt709"])
def test_every_decoder_reads_the_same_frames(video, decoder):
    with VideoSource(video, decoder) as vs:
        assert (vs.width, vs.height) == (W, H) and vs.n_frames == N_FRAMES
        assert vs.fps == pytest.approx(FPS)
        for mode in ("seek", "sequential"):
            got = list(vs.frames(17, 21, mode))
            assert [k for k, _ in got] == [17, 18, 19, 20, 21]
            levels = [float(np.median(f[40:, 50:])) for _, f in got]
            assert levels == pytest.approx([5 * k for k in range(17, 22)], abs=3), (mode, levels)


def test_auto_falls_back_to_bt601_for_small_untagged_videos(video):
    with VideoSource(video, "auto") as vs:
        assert vs.matrix == "bt601" and not vs.full_range
        f601 = next(vs.frames(5, 5))[1]
    with VideoSource(video, "opencv") as vs:
        fcv = next(vs.frames(5, 5))[1]
    # same matrix: only rounding / chroma upsampling differences
    assert np.abs(f601.astype(int) - fcv).mean() < 1.5


def test_bt709_changes_the_saturated_colours_only(video):
    with VideoSource(video, "bt601") as a, VideoSource(video, "bt709") as b:
        fa, fb = next(a.frames(5, 5))[1].astype(int), next(b.frames(5, 5))[1].astype(int)
    assert np.abs(fa[40:, 50:] - fb[40:, 50:]).max() <= 1        # grey: same in both
    assert np.abs(fa[14:26, 24:36] - fb[14:26, 24:36]).max() > 10  # red square: different


def test_region_converts_only_part_of_the_frame(video):
    reg = Region(8, 32, 18, 42)
    with VideoSource(video, "bt709") as a, VideoSource(video, "bt709", reg) as b:
        fa, fb = next(a.frames(3, 3))[1], next(b.frames(3, 3))[1]
    assert np.array_equal(fa[8:32, 18:42], fb[8:32, 18:42])
    assert not fb[:8].any() and not fb[:, 42:].any()


def test_region_union_of_rois():
    from slosh.config import Roi
    r = Region.union(Roi(10, 50, 5, 80), Roi(40, 60, 0, 70), None)
    assert r == Region(10, 60, 0, 80)


def test_unknown_decoder_is_refused(video):
    with pytest.raises(ValueError, match="decoder"):
        VideoSource(video, "bt2020")


# ---------------------------------------------------------------- filters
def test_mode_names():
    assert parse_mode("V_drop") == ("V", "drop")
    assert parse_mode("Lab_b_rise") == ("Lab_b", "rise")
    assert parse_mode("M_zero_cross") == ("M", "zero_cross")
    for bad in ("V", "X_drop", "V_up", "Lab_drop"):
        with pytest.raises(ValueError):
            parse_mode(bad)
    assert len(MODES) == 2 * len(CHANNELS) + 1
    assert "decreasing" in describe_mode("V_drop")
    assert SurfaceParams(mode="V_drop").thr() == -0.001                 # V12 value kept
    assert SurfaceParams(mode="B_drop").thr() < 0 < SurfaceParams(mode="Lab_b_rise").thr()
    assert SurfaceParams(mode="L_drop", threshold=-0.01).thr() == -0.01


SURF = 70


AIR = (250, 250, 245)


def _tank(liquid, air=AIR, h=160, w=120):
    """Air above row SURF, liquid below, with a blurred (real-looking) meniscus."""
    from scipy.ndimage import gaussian_filter1d
    img = np.empty((h, w, 3), float)
    img[:] = air
    img[SURF:] = liquid
    return np.rint(gaussian_filter1d(img, 2.5, axis=0, mode="nearest")).astype(np.uint8)


# dye colour -> filters that must find its surface
DYES = {
    "amber": ((230, 170, 10), ["V_drop", "B_drop", "Lab_b_rise", "RG_rise", "S_rise", "L_drop", "color_rise"]),
    "blue": ((30, 90, 210), ["Lab_b_drop", "R_drop", "L_drop", "S_rise", "color_rise"]),
    "red": ((200, 30, 40), ["Lab_a_rise", "G_drop", "RG_rise", "M_rise", "color_rise"]),
    "green": ((40, 170, 60), ["Lab_a_drop", "R_drop", "color_rise"]),
}


@pytest.mark.parametrize("dye", list(DYES))
def test_filters_find_the_surface_of_each_dye(dye):
    liquid, modes = DYES[dye]
    air = AIR
    img = _tank(liquid, air)
    w = img.shape[1]
    for mode in modes:
        p = SurfaceParams(mode=mode, search_window=60, liquid_rgb=liquid, air_rgb=air)
        prof = detect_surface(img, 5, w - 6, np.full(w, np.nan), SURF - 10, 150, p)
        assert np.nanmedian(prof) == pytest.approx(SURF, abs=1.5), (dye, mode)
        assert np.isfinite(prof[5:w - 5]).all(), (dye, mode)


def test_wrong_direction_finds_nothing():
    img = _tank((230, 170, 10))
    w = img.shape[1]
    prof = detect_surface(img, 5, w - 6, np.full(w, np.nan), SURF, 150, SurfaceParams(mode="V_rise", search_window=60))
    assert np.isnan(prof).all()


def test_color_projection_is_0_on_air_and_1_on_liquid():
    img = _tank((30, 90, 210))
    c = detection_channel(img, "color_rise", liquid_rgb=(30, 90, 210), air_rgb=AIR)
    assert c[0, 0] == pytest.approx(0, abs=1e-5) and c[-1, 0] == pytest.approx(1, abs=1e-5)
    with pytest.raises(ValueError, match="liquid_rgb"):
        detection_channel(img, "color_rise")


def test_integer_and_float_paths_agree():
    """R/G/B/V/RG/M use exact integer sums; the float channel gives the same profile."""
    img = _tank((120, 90, 60))
    w = img.shape[1]
    import slosh.surface as S
    for mode in ("V_drop", "R_drop", "B_drop", "RG_rise", "M_rise"):
        p = SurfaceParams(mode=mode, search_window=60)
        a = detect_surface(img, 5, w - 6, np.full(w, np.nan), SURF, 150, p)
        orig = S._channel_int
        S._channel_int = lambda *_a: None
        try:
            b = detect_surface(img, 5, w - 6, np.full(w, np.nan), SURF, 150, p)
        finally:
            S._channel_int = orig
        assert np.array_equal(a, b, equal_nan=True), mode


# ---------------------------------------------------------------- configuration
BASE = """
[paths]
video = "v_{freq}.mp4"
output_data = "out"
[roi]
y_min = 1
y_max = 10
x_min = 1
x_max = 10
[roi_dots]
y_min = 1
y_max = 10
x_min = 1
x_max = 10
[runs]
freq = ["0900"]
t_start = [1]
t_end = [2]
"""


def _cfg(tmp_path, extra):
    (tmp_path / "c.toml").write_text(BASE + extra, encoding="utf-8")
    return load_config(tmp_path / "c.toml")


def test_config_defaults_keep_the_old_behaviour(tmp_path):
    c = _cfg(tmp_path, "")
    assert (c.decoder, c.filter_mode, c.threshold, c.liquid_rgb) == ("opencv", "V_drop", None, None)


def test_config_reads_decoder_and_filter(tmp_path):
    c = _cfg(tmp_path, '[reading]\ndecoder = "auto"\n[detection]\nfilter_mode = "color_rise"\n'
                       'threshold = 0.004\nliquid_rgb = [250, 190, 10]\nair_rgb = [235, 235, 230]\n')
    assert c.decoder == "auto" and c.filter_mode == "color_rise" and c.threshold == 0.004
    sp = SurfaceParams.from_config(c)
    assert sp.liquid_rgb == (250.0, 190.0, 10.0) and sp.thr() == 0.004


@pytest.mark.parametrize("extra, msg", [
    ('[reading]\ndecoder = "ffmpeg"\n', "decoder"),
    ('[detection]\nfilter_mode = "V_down"\n', "filter_mode"),
    ('[detection]\nliquid_rgb = [1, 2]\n', "liquid_rgb"),
])
def test_config_errors(tmp_path, extra, msg):
    with pytest.raises(ValueError, match=msg):
        _cfg(tmp_path, extra)
