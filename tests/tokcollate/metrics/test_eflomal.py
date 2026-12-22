"""Baseline tests for the Eflomal metric and its score-file handling."""

import math
from pathlib import Path
from typing import ClassVar, TextIO

import numpy as np
import pytest

from tokcollate.metrics import eflomal as eflomal_module
from tokcollate.metrics.eflomal import EflomalScore


class ToyData:
    """Small deterministic parallel corpus for Eflomal smoke tests."""

    texts: ClassVar[dict[str, list[list[str]]]] = {
        "src": [["a", "b"], ["c", "d"], ["a", "d"], ["b", "c"], ["a", "c"]],
        "tgt": [["x", "y"], ["z", "w"], ["x", "w"], ["y", "z"], ["x", "z"]],
    }

    def get_system_text(self, system_label: str, language: str) -> list[list[str]]:  # noqa: ARG002
        return self.texts[language]


def build_metric() -> EflomalScore:
    return EflomalScore(metric="eflomal", metric_label="eflomal_baseline")


def test_score_parses_and_averages_finite_scores(monkeypatch):
    """Read scores written by Eflomal and exclude infinities before averaging."""

    class FakeAligner:
        def align(
            self,
            _src: TextIO,
            _tgt: TextIO,
            scores_filename_fwd: str,
            scores_filename_rev: str,
        ) -> None:
            Path(scores_filename_fwd).write_text("1\ninf\nnan\n", encoding="utf-8")
            Path(scores_filename_rev).write_text("3\n4\n-inf\n", encoding="utf-8")

    monkeypatch.setattr(eflomal_module.eflomal, "Aligner", FakeAligner)

    score = build_metric().score(ToyData(), "toy", "src", "tgt")

    assert score == pytest.approx(2.25)


def test_real_aligner_returns_finite_toy_score():
    """Exercise the installed Eflomal implementation on a tiny parallel corpus."""
    score = build_metric().score(ToyData(), "toy", "src", "tgt")

    assert np.isscalar(score)
    assert math.isfinite(score)


def test_batched_result_is_square_and_symmetric():
    """Check the existing mirrored batch output without assuming run determinism."""
    result = build_metric().score_batched(ToyData(), "toy", ["src", "tgt"])

    assert result.shape == (2, 2)
    np.testing.assert_array_equal(result, result.T)
