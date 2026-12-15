"""Verify the experimental sparse PMI implementation against the current metric."""

import random
from collections import Counter

import numpy as np
import pytest

from scripts.benchmark_pmi_sparse import incidence_matrix, sparse_pmi
from tokcollate.metrics.pmi import PointwiseMutualInformationMetric
from tokcollate.utils import get_vocabulary


@pytest.mark.parametrize("minimum", [1, 2, 5, 1000])
@pytest.mark.parametrize("cutoff", [None, 4])
def test_sparse_matches_current_with_unequal_texts(minimum, cutoff):
    rng = random.Random(42)
    src = [rng.choices("abcdef", k=rng.randrange(0, 8)) for _ in range(60)]
    tgt = [rng.choices("uvwxyz", k=rng.randrange(0, 8)) for _ in range(43)]
    vocab_src = get_vocabulary(src, cutoff)
    vocab_tgt = get_vocabulary(tgt, cutoff)
    metric = PointwiseMutualInformationMetric(
        metric="pointwise_mutual_information", metric_label="sparse_test", min_cooccurrence=minimum
    )

    expected = metric._compute_pmi(src, tgt, vocab_src, vocab_tgt)
    actual = sparse_pmi(metric, src, tgt, vocab_src, vocab_tgt)

    np.testing.assert_allclose(sorted(actual), sorted(expected), rtol=1e-12, atol=1e-12)


def test_sparse_counts_do_not_overflow_at_256():
    metric = PointwiseMutualInformationMetric(metric="pointwise_mutual_information", metric_label="sparse_test")
    src = [["a", "a", "b"]] * 300
    tgt = [["x", "x"]] * 300
    vocab_src = get_vocabulary(src)
    vocab_tgt = get_vocabulary(tgt)

    src_matrix = incidence_matrix(metric._prepare_sentences(src, vocab_src), vocab_src)
    tgt_matrix = incidence_matrix(metric._prepare_sentences(tgt, vocab_tgt), vocab_tgt)
    np.testing.assert_array_equal((src_matrix.T @ tgt_matrix).toarray(), [[300], [300]])
    expected = metric._compute_pmi(src, tgt, vocab_src, vocab_tgt)
    actual = sparse_pmi(metric, src, tgt, vocab_src, vocab_tgt)

    np.testing.assert_allclose(sorted(actual), sorted(expected), rtol=1e-12, atol=1e-12)


@pytest.mark.parametrize("minimum", [1, 2])
def test_sparse_empty_and_zero_marginals(minimum):
    metric = PointwiseMutualInformationMetric(
        metric="pointwise_mutual_information", metric_label="sparse_test", min_cooccurrence=minimum
    )
    assert sparse_pmi(metric, [], [], Counter(), Counter()) == [0.0]
    if minimum == 1:
        with pytest.raises(ZeroDivisionError):
            sparse_pmi(metric, [["a"]], [["x"]], Counter(a=0), Counter(x=1))
    else:
        assert sparse_pmi(metric, [["a"]], [["x"]], Counter(a=0), Counter(x=1)) == [0.0]
