import numpy as np
from attrs import define, field, validators
from scipy.spatial.distance import jensenshannon

from tokcollate.data import TokCollateData
from tokcollate.metrics import TokCollateMultilingualMetric, register_metric
from tokcollate.utils import get_unigram_distribution, get_vocabulary

_LANGUAGE_BLOCK_SIZE = 8


@register_metric("jensen_shannon_divergence")
@define(kw_only=True)
class JensenShannonDivergenceMetric(TokCollateMultilingualMetric):
    """Measures the Jensen-Shannon Divergence over the (parallel) text vocabulary distributions.
    TODO: expand this

    Args:
        vocab_most_common (int): vocabulary cut-off (only the n most common entries are considered)
    """

    vocab_most_common: int = field(validator=validators.optional(validators.instance_of(int)), default=None)

    def score(self, data: TokCollateData, system_label: str, src_lang: str, tgt_lang: str) -> float:
        text_src = data.get_system_text(system_label=system_label, language=src_lang)
        text_tgt = data.get_system_text(system_label=system_label, language=tgt_lang)
        text_all = data.get_system_text(system_label=system_label)
        vocab = get_vocabulary(text_all, self.vocab_most_common)

        unigram_probs_src = get_unigram_distribution(text_src, vocab=vocab)
        unigram_probs_tgt = get_unigram_distribution(text_tgt, vocab=vocab)

        return jensenshannon(unigram_probs_src, unigram_probs_tgt)

    def score_batched(self, data: TokCollateData, system_label: str, languages: list[str]) -> np.ndarray:
        """Compute pairwise distances without allocating a vocabulary-by-languages-squared array."""
        text_all = data.get_system_text(system_label=system_label)
        vocab = get_vocabulary(text_all, self.vocab_most_common)
        unigram_probs = np.stack(
            [
                get_unigram_distribution(data.get_system_text(system_label=system_label, language=lang), vocab=vocab)
                for lang in languages
            ],
            axis=1,
        )
        result = np.empty((len(languages), len(languages)))
        for i in range(0, len(languages), _LANGUAGE_BLOCK_SIZE):
            src = unigram_probs[:, i : i + _LANGUAGE_BLOCK_SIZE]
            for j in range(i, len(languages), _LANGUAGE_BLOCK_SIZE):
                tgt = unigram_probs[:, j : j + _LANGUAGE_BLOCK_SIZE]
                distances = jensenshannon(src[:, :, None], tgt[:, None, :])
                result[i : i + src.shape[1], j : j + tgt.shape[1]] = distances
                if i != j:
                    result[j : j + tgt.shape[1], i : i + src.shape[1]] = distances.T
        return result
