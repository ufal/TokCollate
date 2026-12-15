"""Regression tests for PMI pair scoring."""

import math
import random
from collections import Counter
from itertools import product

import numpy as np
import pytest

from tokcollate.metrics.pmi import PointwiseMutualInformationMetric


@pytest.mark.parametrize("minimum", [1, 2, 5])
@pytest.mark.parametrize("vocab_cutoff", [None, 4])
def test_pmi_matches_scalar_reference(minimum, vocab_cutoff):
    """Match a scalar reference with repeated tokens, cutoffs, and uneven texts."""
    rng = random.Random(42)
    src = [rng.choices("abcdef", k=rng.randrange(1, 8)) for _ in range(50)]
    tgt = [rng.choices("uvwxyz", k=rng.randrange(1, 8)) for _ in range(43)]
    vocab_src = Counter(tok for sentence in src for tok in sentence)
    vocab_tgt = Counter(tok for sentence in tgt for tok in sentence)
    if vocab_cutoff is not None:
        vocab_src = Counter(dict(vocab_src.most_common(vocab_cutoff)))
        vocab_tgt = Counter(dict(vocab_tgt.most_common(vocab_cutoff)))

    pairs = Counter(
        pair
        for src_sentence, tgt_sentence in zip(src, tgt, strict=False)
        for pair in product(set(src_sentence) & vocab_src.keys(), set(tgt_sentence) & vocab_tgt.keys())
    )
    total_pairs = sum(pairs.values())
    expected = [
        math.log2((count / total_pairs) / ((vocab_src[a] / vocab_src.total()) * (vocab_tgt[b] / vocab_tgt.total())))
        for (a, b), count in pairs.items()
        if count >= minimum
    ] or [0.0]
    metric = PointwiseMutualInformationMetric(
        metric="pointwise_mutual_information", metric_label="vectorized_reference", min_cooccurrence=minimum
    )

    result = metric._compute_pmi(src, tgt, vocab_src, vocab_tgt)

    assert sorted(result) == pytest.approx(sorted(expected), rel=1e-12, abs=1e-12)


def test_pmi_applies_logarithm_to_all_retained_pairs_at_once(monkeypatch):
    """Evaluate logarithms using an array rather than one call per pair."""
    metric = PointwiseMutualInformationMetric(metric="pointwise_mutual_information", metric_label="vectorized_log")
    original_log2 = np.log2
    inputs = []

    def record_log2(values) -> np.ndarray:
        inputs.append(values)
        return original_log2(values)

    monkeypatch.setattr(np, "log2", record_log2)
    result = metric._compute_pmi([["a", "b"]], [["x", "y"]], Counter(a=1, b=1), Counter(x=1, y=1))

    assert result == pytest.approx([0.0] * 4)
    assert len(inputs) == 1
    assert isinstance(inputs[0], np.ndarray)
    assert inputs[0].shape == (4,)


def test_pmi_excludes_nonpositive_marginals():
    """Invalid marginals are excluded without changing the joint denominator."""
    metric = PointwiseMutualInformationMetric(metric="pointwise_mutual_information", metric_label="invalid_marginals")

    result = metric._compute_pmi([["a", "b", "c"]], [["x"]], Counter(a=0, b=2, c=-1), Counter(x=1))

    assert result == pytest.approx([math.log2(1 / 6)])


def test_pmi_sparse_cooccurrence_counts_above_255():
    """Use integer multiplication rather than Boolean or 8-bit counts."""
    metric = PointwiseMutualInformationMetric(metric="pointwise_mutual_information", metric_label="large_count")
    src = [["a", "a", "b"]] * 300
    tgt = [["x", "x"]] * 300
    vocab_src = Counter(a=600, b=300)
    vocab_tgt = Counter(x=600)
    src_matrix = metric._prepare_matrix(metric._prepare_sentences(src, vocab_src), vocab_src)
    tgt_matrix = metric._prepare_matrix(metric._prepare_sentences(tgt, vocab_tgt), vocab_tgt)

    np.testing.assert_array_equal((src_matrix.T @ tgt_matrix).toarray(), [[300], [300]])
    assert sorted(metric._compute_pmi(src, tgt, vocab_src, vocab_tgt)) == pytest.approx(
        sorted([math.log2(3 / 4), math.log2(3 / 2)])
    )


@pytest.mark.parametrize("minimum", [1, 2])
def test_pmi_zero_total_vocabulary_preserves_existing_behavior(minimum):
    """A zero marginal total raises only if a pair survives the threshold."""
    metric = PointwiseMutualInformationMetric(
        metric="pointwise_mutual_information", metric_label="zero_total", min_cooccurrence=minimum
    )
    if minimum == 1:
        with pytest.raises(ZeroDivisionError):
            metric._compute_pmi([["a"]], [["x"]], Counter(a=0), Counter(x=1))
    else:
        assert metric._compute_pmi([["a"]], [["x"]], Counter(a=0), Counter(x=1)) == [0.0]
