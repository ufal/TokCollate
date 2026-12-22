"""Verify the experimental sparse PMI implementation against the current metric."""

import random
from collections import Counter

import numpy as np
import pytest
from scipy.sparse import csr_matrix

from tokcollate.metrics.pmi import PointwiseMutualInformationMetric
from tokcollate.utils import get_vocabulary


def incidence_matrix(sentences: list[set[str]], vocab: Counter) -> csr_matrix:
    """Build an integer sentence-by-token matrix from deduplicated sentences."""
    token_ids = {token: index for index, token in enumerate(vocab)}
    indptr = np.empty(len(sentences) + 1, dtype=np.int64)
    indptr[0] = 0
    indices = []
    for row, sentence in enumerate(sentences):
        indices.extend(token_ids[token] for token in sentence)
        indptr[row + 1] = len(indices)
    return csr_matrix(
        (np.ones(len(indices), dtype=np.int64), np.asarray(indices, dtype=np.int64), indptr),
        shape=(len(sentences), len(vocab)),
    )


def sparse_pmi(
    metric: PointwiseMutualInformationMetric,
    text_src: list[list[str]],
    text_tgt: list[list[str]],
    vocab_src: Counter,
    vocab_tgt: Counter,
) -> list[float]:
    """Prototype current PMI with sparse sentence-token matrices."""
    n_sentences = min(len(text_src), len(text_tgt))
    src = metric._prepare_sentences(text_src[:n_sentences], vocab_src)
    tgt = metric._prepare_sentences(text_tgt[:n_sentences], vocab_tgt)
    joint = (incidence_matrix(src, vocab_src).T @ incidence_matrix(tgt, vocab_tgt)).tocoo()
    total_pairs = int(joint.data.sum(dtype=np.int64))
    if total_pairs == 0:
        return [0.0]

    keep = joint.data >= metric.min_cooccurrence
    if not np.any(keep):
        return [0.0]
    total_src = sum(vocab_src.values())
    total_tgt = sum(vocab_tgt.values())
    if total_src == 0 or total_tgt == 0:
        err_msg = "division by zero"
        raise ZeroDivisionError(err_msg)

    src_counts = np.fromiter(vocab_src.values(), dtype=np.float64)
    tgt_counts = np.fromiter(vocab_tgt.values(), dtype=np.float64)
    p_src = src_counts[joint.row[keep]] / total_src
    p_tgt = tgt_counts[joint.col[keep]] / total_tgt
    valid = (p_src > 0) & (p_tgt > 0)
    if not np.any(valid):
        return [0.0]
    p_joint = joint.data[keep][valid] / total_pairs
    return np.log2(p_joint / (p_src[valid] * p_tgt[valid])).tolist()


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
