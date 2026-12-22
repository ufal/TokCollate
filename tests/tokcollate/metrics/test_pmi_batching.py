"""Tests for PMI batch computation."""

from collections import Counter

import numpy as np
import pytest
from scipy.sparse import csr_matrix

from tokcollate.data import TokCollateData
from tokcollate.metrics.pmi import PointwiseMutualInformationMetric


@pytest.mark.parametrize("languages", [[], ["src"], ["src", "tgt"], ["src", "tgt", "src", "empty"]])
def test_pmi_batch_computes_each_index_pair_once(tmp_path, monkeypatch, languages):
    """Mirror results without treating duplicate language labels as diagonal entries."""
    system_dir = tmp_path / "system"
    system_dir.mkdir()
    (system_dir / "src.txt").write_text("a a b\na c\nd\n", encoding="utf-8")
    (system_dir / "tgt.txt").write_text("x y x\ny\nz\n", encoding="utf-8")
    (system_dir / "empty.txt").write_text("", encoding="utf-8")
    data = TokCollateData(data_dir=tmp_path, systems=["system"], languages=["src", "tgt", "empty"])
    metric = PointwiseMutualInformationMetric(metric="pointwise_mutual_information", metric_label="batch_test")
    original_compute = PointwiseMutualInformationMetric._compute_pmi_prepared
    calls = []

    def count_compute(self, text_src, text_tgt, vocab_src, vocab_tgt) -> list[float]:
        calls.append((text_src, text_tgt))
        return original_compute(self, text_src, text_tgt, vocab_src, vocab_tgt)

    monkeypatch.setattr(PointwiseMutualInformationMetric, "_compute_pmi_prepared", count_compute)
    result = metric.score_batched(data, "system", languages)

    assert len(calls) == len(languages) * (len(languages) - 1) // 2
    assert result.shape == (len(languages), len(languages))
    np.testing.assert_array_equal(np.diag(result), np.zeros(len(languages)))
    np.testing.assert_array_equal(result, result.T)
    for i, src in enumerate(languages):
        for j, tgt in enumerate(languages):
            if i != j:
                assert result[i, j] == pytest.approx(metric.score(data, "system", src, tgt))


@pytest.mark.parametrize("minimum", [1, 2, 5])
@pytest.mark.parametrize("aggregation", ["mean", "sum", "median", "var"])
def test_pmi_batch_reuses_filtered_sentences(tmp_path, monkeypatch, minimum, aggregation):
    """Prepare each unique language once while preserving pairwise scores."""
    system_dir = tmp_path / "system"
    system_dir.mkdir()
    (system_dir / "src.txt").write_text("a a b\na c\nd\n", encoding="utf-8")
    (system_dir / "tgt.txt").write_text("x y x\ny\nz\n", encoding="utf-8")
    (system_dir / "short.txt").write_text("x y x\ny\n", encoding="utf-8")
    data = TokCollateData(data_dir=tmp_path, systems=["system"], languages=["src", "tgt", "short"])
    metric = PointwiseMutualInformationMetric(
        metric="pointwise_mutual_information",
        metric_label="prepared_test",
        vocab_most_common=2,
        min_cooccurrence=minimum,
        aggregation=aggregation,
    )
    languages = ["src", "tgt", "short", "src"]
    expected = {
        (i, j): metric.score(data, "system", src, tgt)
        for i, src in enumerate(languages)
        for j, tgt in enumerate(languages)
        if i != j
    }
    original_prepare = PointwiseMutualInformationMetric._prepare_sentences
    original_matrix = PointwiseMutualInformationMetric._prepare_matrix
    prepared = []
    matrices = []

    def count_prepare(text, vocab) -> list[set[str]]:
        prepared.append(text)
        return original_prepare(text, vocab)

    def count_matrix(sentences, vocab) -> csr_matrix:
        matrices.append(sentences)
        return original_matrix(sentences, vocab)

    monkeypatch.setattr(PointwiseMutualInformationMetric, "_prepare_sentences", staticmethod(count_prepare))
    monkeypatch.setattr(PointwiseMutualInformationMetric, "_prepare_matrix", staticmethod(count_matrix))
    result = metric.score_batched(data, "system", languages)

    assert len(prepared) == len(set(languages))
    assert len(matrices) == len(set(languages))
    assert prepared[0] is data.get_system_text("system", "src")
    assert original_prepare(prepared[0], Counter({"a": 3, "b": 1})) == [{"a", "b"}, {"a"}, set()]
    for (i, j), score in expected.items():
        assert result[i, j] == pytest.approx(score)
