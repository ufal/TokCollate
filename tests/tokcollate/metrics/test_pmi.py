"""Tests for the Pointwise Mutual Information metric."""

from collections import Counter
from math import log2

import numpy as np
import pytest

from tokcollate.data import TokCollateData
from tokcollate.metrics import build_metric
from tokcollate.metrics.pmi import PointwiseMutualInformationMetric


@pytest.fixture()
def pmi_data(tmp_path):
    """Create a small corpus with repeated tokens and unequal text lengths."""
    system_dir = tmp_path / "system"
    system_dir.mkdir()
    (system_dir / "src.txt").write_text("a a b\na c\nd\n", encoding="utf-8")
    (system_dir / "tgt.txt").write_text("x y x\ny\nz\n", encoding="utf-8")
    (system_dir / "short.txt").write_text("x y x\ny\n", encoding="utf-8")
    (system_dir / "empty.txt").write_text("", encoding="utf-8")
    return TokCollateData(data_dir=tmp_path, systems=["system"], languages=["src", "tgt", "short", "empty"])


def make_metric(**kwargs: str | int):
    """Construct an independent metric without using the global instance registry."""
    return PointwiseMutualInformationMetric(metric="pointwise_mutual_information", metric_label="baseline", **kwargs)


@pytest.mark.parametrize(
    ("minimum", "expected"),
    [
        (1, [log2(5 / 7), log2(10 / 7), log2(15 / 7), log2(15 / 7), log2(15 / 7), log2(30 / 7)]),
        (2, [log2(10 / 7)]),
        (3, [0.0]),
    ],
)
def test_pmi_exact_scores_with_repeated_tokens(pmi_data, minimum, expected):
    """Count each token once per sentence while retaining token-frequency marginals."""
    src = pmi_data.get_system_text("system", "src")
    tgt = pmi_data.get_system_text("system", "tgt")
    metric = make_metric(min_cooccurrence=minimum)

    scores = metric._compute_pmi(
        src, tgt, Counter(token for line in src for token in line), Counter(token for line in tgt for token in line)
    )

    assert sorted(scores) == pytest.approx(sorted(expected))


@pytest.mark.parametrize(
    ("aggregation", "expected"),
    [
        ("mean", lambda scores: sum(scores) / len(scores)),
        ("sum", sum),
        ("median", lambda scores: (sorted(scores)[2] + sorted(scores)[3]) / 2),
        ("var", lambda scores: sum((score - sum(scores) / len(scores)) ** 2 for score in scores) / len(scores)),
    ],
)
def test_pmi_aggregation_and_batched_symmetry(pmi_data, aggregation, expected):
    """Individual and batched scores agree off diagonal for every aggregation mode."""
    metric = make_metric(aggregation=aggregation)
    languages = ["src", "tgt", "short", "empty"]
    scores = [log2(5 / 7), log2(10 / 7), *[log2(15 / 7)] * 3, log2(30 / 7)]

    assert metric.score(pmi_data, "system", "src", "tgt") == pytest.approx(expected(scores))
    result = metric.score_batched(pmi_data, "system", languages)
    assert result.shape == (len(languages), len(languages))
    np.testing.assert_array_equal(np.diag(result), np.zeros(len(languages)))
    np.testing.assert_allclose(result, result.T, rtol=1e-12, atol=1e-12)
    for i, src in enumerate(languages):
        for j, tgt in enumerate(languages):
            if i != j:
                assert result[i, j] == pytest.approx(metric.score(pmi_data, "system", src, tgt))


def test_pmi_vocabulary_cutoff(pmi_data):
    """Normalize marginals and pair totals using the selected vocabulary only."""
    metric = make_metric(vocab_most_common=2)
    expected = [log2(8 / 15), log2(16 / 15), log2(8 / 5), log2(8 / 5)]

    assert metric.score(pmi_data, "system", "src", "tgt") == pytest.approx(sum(expected) / len(expected))


def test_pmi_unequal_sentence_counts(pmi_data):
    """Unpaired sentences affect marginals but do not contribute co-occurrences."""
    metric = make_metric()
    src = pmi_data.get_system_text("system", "src")
    tgt = pmi_data.get_system_text("system", "short")
    expected = [log2(2 / 3), log2(4 / 3), 1.0, 1.0, 1.0]

    scores = metric._compute_pmi(
        src, tgt, Counter(token for line in src for token in line), Counter(token for line in tgt for token in line)
    )
    assert sorted(scores) == pytest.approx(sorted(expected))


def test_pmi_no_cooccurrence_after_vocabulary_filter(pmi_data):
    """Return the existing zero fallback when no selected tokens co-occur."""
    metric = make_metric()
    src = pmi_data.get_system_text("system", "src")
    tgt = pmi_data.get_system_text("system", "short")

    assert metric._compute_pmi(src, tgt, Counter({"d": 1}), Counter({"x": 2})) == [0.0]


def test_pmi_basic():
    """Test basic PMI computation with simple parallel data."""

    # Create simple test data
    # Source: "a b" appears twice, target: "x y" appears twice
    # This should create a strong association between a-x, a-y, b-x, b-y
    text_src = [["a", "b"], ["a", "b"], ["c"]]
    text_tgt = [["x", "y"], ["x", "y"], ["z"]]

    # We'll test using the internal methods directly
    metric = build_metric(
        metric="pointwise_mutual_information",
        metric_label="test_pmi",
        vocab_most_common=None,
        min_cooccurrence=1,
        aggregation="mean",
    )

    vocab_src = Counter({"a": 2, "b": 2, "c": 1})
    vocab_tgt = Counter({"x": 2, "y": 2, "z": 1})

    pmi_scores = metric._compute_pmi(text_src, text_tgt, vocab_src, vocab_tgt)

    # Should have PMI scores for co-occurring pairs
    assert len(pmi_scores) > 0
    assert all(isinstance(score, float) for score in pmi_scores)


def test_pmi_min_cooccurrence():
    """Test that min_cooccurrence filters rare pairs."""
    text_src = [["a"], ["b"], ["c"]]
    text_tgt = [["x"], ["y"], ["z"]]

    vocab_src = Counter({"a": 1, "b": 1, "c": 1})
    vocab_tgt = Counter({"x": 1, "y": 1, "z": 1})

    # With min_cooccurrence=1, should get all pairs
    metric_min1 = build_metric(
        metric="pointwise_mutual_information", metric_label="test_pmi_min1", min_cooccurrence=1, aggregation="mean"
    )
    pmi_scores_min1 = metric_min1._compute_pmi(text_src, text_tgt, vocab_src, vocab_tgt)

    # With min_cooccurrence=2, should filter out single occurrences
    metric_min2 = build_metric(
        metric="pointwise_mutual_information", metric_label="test_pmi_min2", min_cooccurrence=2, aggregation="mean"
    )
    pmi_scores_min2 = metric_min2._compute_pmi(text_src, text_tgt, vocab_src, vocab_tgt)

    # Should have fewer or equal scores with higher min_cooccurrence
    # (or just [0.0] if all filtered out)
    assert len(pmi_scores_min2) <= len(pmi_scores_min1)


def test_pmi_identical_sentences():
    """Test PMI when source and target are identical."""
    text_same = [["a", "b", "c"], ["d", "e", "f"]]

    vocab = Counter({"a": 1, "b": 1, "c": 1, "d": 1, "e": 1, "f": 1})

    metric = build_metric(metric="pointwise_mutual_information", metric_label="test_pmi_identical", aggregation="mean")

    pmi_scores = metric._compute_pmi(text_same, text_same, vocab, vocab)

    # Should have positive PMI scores since tokens co-occur with themselves
    assert len(pmi_scores) > 0
    avg_pmi = metric._aggregate_scores(pmi_scores)
    assert avg_pmi > 0  # Positive PMI indicates association


def test_pmi_empty_input():
    """Test PMI with empty input."""
    metric = build_metric(metric="pointwise_mutual_information", metric_label="test_pmi_empty", aggregation="mean")

    vocab = Counter()
    pmi_scores = metric._compute_pmi([], [], vocab, vocab)

    # Should return [0.0] for empty input
    assert pmi_scores == [0.0]
    assert metric._aggregate_scores(pmi_scores) == 0.0
