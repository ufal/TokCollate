"""Regression tests for bounded Jensen-Shannon batching."""

import numpy as np
import pytest
from scipy.spatial.distance import jensenshannon

from tokcollate.metrics import jensen_shannon as js_module
from tokcollate.metrics.jensen_shannon import JensenShannonDivergenceMetric
from tokcollate.utils import get_unigram_distribution, get_vocabulary


class TextData:
    def __init__(self, texts) -> None:
        self.texts = texts

    def get_system_text(self, system_label, language=None):  # noqa: ARG002
        if language is None:
            return [line for text in self.texts.values() for line in text]
        return self.texts[language]


def reference_batch(data, languages, cutoff):
    vocab = get_vocabulary(data.get_system_text("test"), cutoff)
    probabilities = np.stack(
        [get_unigram_distribution(data.get_system_text("test", lang), vocab=vocab) for lang in languages], axis=1
    )
    return jensenshannon(probabilities[:, :, None], probabilities[:, None, :])


@pytest.mark.parametrize("cutoff", [None, 2, 0])
@pytest.mark.parametrize("languages", [["a"], ["a", "b", "c", "d", "e"], ["b", "a", "b", "c"]])
def test_blocked_batch_matches_original(monkeypatch, cutoff, languages):
    monkeypatch.setattr(js_module, "_LANGUAGE_BLOCK_SIZE", 2)
    data = TextData({"a": [["x", "x", "z"]], "b": [["y", "z"]], "c": [["x"]], "d": [["y"]], "e": [["z"]]})
    metric = JensenShannonDivergenceMetric(
        metric="jensen_shannon_divergence", metric_label="js", vocab_most_common=cutoff
    )

    with np.errstate(divide="ignore", invalid="ignore"):
        expected = reference_batch(data, languages, cutoff)
        actual = metric.score_batched(data, "test", languages)

    np.testing.assert_allclose(actual, expected, rtol=1e-13, atol=1e-15, equal_nan=True)


def test_blocked_batch_preserves_zero_mass_nan(monkeypatch):
    monkeypatch.setattr(js_module, "_LANGUAGE_BLOCK_SIZE", 1)
    data = TextData({"a": [["common", "common"]], "b": [["other"]]})
    metric = JensenShannonDivergenceMetric(metric="jensen_shannon_divergence", metric_label="js", vocab_most_common=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        actual = metric.score_batched(data, "test", ["a", "b"])
        expected = reference_batch(data, ["a", "b"], 1)
    np.testing.assert_allclose(actual, expected, equal_nan=True)


def test_blocked_batch_limits_scipy_input_shapes(monkeypatch):
    block_size = 2
    monkeypatch.setattr(js_module, "_LANGUAGE_BLOCK_SIZE", block_size)
    data = TextData({str(i): [[str(i), "shared"]] for i in range(5)})
    metric = JensenShannonDivergenceMetric(metric="jensen_shannon_divergence", metric_label="js")
    scipy_shapes = []

    def record_shapes(source, target) -> np.ndarray:
        scipy_shapes.append((source.shape, target.shape))
        return jensenshannon(source, target)

    monkeypatch.setattr(js_module, "jensenshannon", record_shapes)
    actual = metric.score_batched(data, "test", list(data.texts))

    assert actual.shape == (5, 5)
    assert len(scipy_shapes) == sum(range(1, 4))
    assert all(src[1] <= block_size and tgt[2] <= block_size for src, tgt in scipy_shapes)
    np.testing.assert_allclose(actual, actual.T)


def test_empty_language_list_preserves_error():
    metric = JensenShannonDivergenceMetric(metric="jensen_shannon_divergence", metric_label="js")
    with pytest.raises(ValueError, match="need at least one array to stack"):
        metric.score_batched(TextData({}), "test", [])
