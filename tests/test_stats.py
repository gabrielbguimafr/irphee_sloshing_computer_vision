"""Barras de erro e picos por ciclo (stats.py, findpeaks MATLAB, erro da fase)."""

import numpy as np
import pytest

from slosh.config import _tipo_erro
from slosh.matlab_compat import fillmissing_linear_interior, findpeaks
from slosh.physics import phase_fit, phase_segment_deviations, semi_amplitude_samples
from slosh.stats import erro_media, picos_por_ciclo


def test_erro_media_std_e_sem():
    x = np.array([1.0, 2.0, 3.0, 4.0, np.nan])
    s = np.std([1, 2, 3, 4], ddof=1)
    assert erro_media(x, "std") == pytest.approx(s)
    assert erro_media(x, "sem") == pytest.approx(s / 2)          # n_eff = 4 amostras válidas
    assert erro_media(x, "SEM", n_eff=16) == pytest.approx(s / 4)
    assert np.isnan(erro_media([1.0, np.nan], "std"))
    with pytest.raises(ValueError):
        erro_media(x, "var")


def test_tipo_erro_config():
    assert _tipo_erro("SEM") == "sem"
    with pytest.raises(ValueError):
        _tipo_erro("mad")


def test_findpeaks_plato_e_pontas():
    # platô em [2,3] -> 1º índice; as pontas (índices 0 e 6) nunca são picos
    pks, locs = findpeaks(np.array([5, 1, 3, 3, 1, 2, 9.0]))
    assert locs.tolist() == [2]
    assert pks.tolist() == [3]


def test_findpeaks_distancia_inclusiva_como_matlab():
    # picos em 2 (altura 5) e 5 (altura 4): distância 3.
    y = np.array([0, 1, 5, 1, 2, 4, 0, 0.0])
    assert findpeaks(y, 2)[1].tolist() == [2, 5]
    assert findpeaks(y, 3)[1].tolist() == [2]   # MATLAB descarta distância <= d


def test_fillmissing_linear_interior():
    x = np.array([np.nan, 1.0, np.nan, 3.0, np.nan])
    out = fillmissing_linear_interior(x)
    assert np.isnan(out[0]) and np.isnan(out[-1])
    assert out[2] == pytest.approx(2.0)


def test_picos_por_ciclo_um_por_periodo():
    fps, f = 30.0, 1.2
    t = np.arange(0, 20, 1 / fps)
    # crista alternando entre as paredes: conteúdo forte em 2f
    serie = 10 + 3 * np.cos(2 * np.pi * f * t) + 2 * np.cos(4 * np.pi * f * t)
    serie[50:53] = np.nan                            # lacuna interna
    amp, picos = picos_por_ciclo(serie, fps, f)
    assert abs(picos.size - 20 * f) <= 1            # ~1 pico por ciclo
    assert amp == pytest.approx(15, abs=0.1)


def test_picos_por_ciclo_invalida():
    amp, picos = picos_por_ciclo(np.full(10, np.nan), 30, 1)
    assert np.isnan(amp) and picos.size == 0


def test_semi_amplitude_samples():
    t = np.arange(0, 10, 1 / 60)
    v, s = semi_amplitude_samples(3 * np.sin(2 * np.pi * t))
    assert v == pytest.approx(3, abs=0.01)
    assert s.size == 20                              # 10 picos + 10 vales


def test_phase_segment_deviations_sem_ruido():
    fps, f = 30.0, 1.2
    om = 2 * np.pi * f
    t = np.arange(0, 20, 1 / fps)
    tank = 5 * np.cos(om * t + 0.3)
    cm = 2 * np.cos(om * t + 0.3 - 2.0)
    d, *_ = phase_fit(t, tank, cm, om)
    dev = phase_segment_deviations(t, tank, cm, om, f, fps, np.radians(d))
    assert dev.size == 11                            # floor((20 - 1/30)/(2/1.2)) segmentos inteiros
    # Mesmo sem ruído sobra ~1°: o detrend linear em segmentos de só 2
    # períodos tira parte do próprio cosseno (viés do método, igual no V12).
    assert np.max(np.abs(dev)) < 2.0
    assert erro_media(dev, "std") < 1.0

    rng = np.random.default_rng(0)
    dev_ruido = phase_segment_deviations(t, tank, cm + rng.normal(0, 0.5, t.size), om, f, fps, np.radians(d))
    assert erro_media(dev_ruido, "std") > erro_media(dev, "std")
