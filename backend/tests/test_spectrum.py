import numpy as np
import pytest

from eeg_backend.acquisition import spectrum


@pytest.mark.parametrize(
    ("rate", "size"), [(250, 256), (500, 512), (1000, 1024)],
)
def test_openbci_amplitude_matches_hamming_normalized_sine(rate, size):
    sample = np.arange(size)
    eeg = [600 + 25 * np.sin(2 * np.pi * 20 * sample / size)]
    assert spectrum.fft_window_size(rate) == size
    result = spectrum.amplitude_spectrum(eeg, size)
    assert len(result[0]) == size // 2 + 1
    assert np.argmax(result[0]) == 20
    assert result[0][20] == pytest.approx(13.5, abs=0.06)
    assert result[0][0] < 0.02
    assert spectrum.amplitude_spectrum(eeg[0][None, :-1], size) is None


@pytest.mark.parametrize(("end", "continuity_start", "start", "ready", "history"), [
    (1255, 1000, 1000, False, 255),
    (1256, 1000, 1000, True, 256),
    (6499, 1000, 6243, True, 5499),
    (6500, 1000, 6244, True, None),
    (256, 0, 0, True, None),
])
def test_spectrum_window_respects_continuity_and_filter_history(
    end, continuity_start, start, ready, history,
):
    window = spectrum.SpectrumWindow(end, 256, continuity_start)
    assert window.start == start
    assert window.ready is ready
    assert window.filter_history(5500) == history
