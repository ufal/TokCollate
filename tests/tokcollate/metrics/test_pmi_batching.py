"""Tests for PMI batch computation."""

import numpy as np
import pytest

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
    original_compute = PointwiseMutualInformationMetric._compute_pmi
    calls = []

    def count_compute(self, text_src, text_tgt, vocab_src, vocab_tgt) -> list[float]:
        calls.append((text_src, text_tgt))
        return original_compute(self, text_src, text_tgt, vocab_src, vocab_tgt)

    monkeypatch.setattr(PointwiseMutualInformationMetric, "_compute_pmi", count_compute)
    result = metric.score_batched(data, "system", languages)

    assert len(calls) == len(languages) * (len(languages) - 1) // 2
    assert result.shape == (len(languages), len(languages))
    np.testing.assert_array_equal(np.diag(result), np.zeros(len(languages)))
    np.testing.assert_array_equal(result, result.T)
    for i, src in enumerate(languages):
        for j, tgt in enumerate(languages):
            if i != j:
                assert result[i, j] == pytest.approx(metric.score(data, "system", src, tgt))
