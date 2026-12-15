from collections import Counter, defaultdict

import numpy as np
from attrs import define, field, validators

from tokcollate.data import TextType, TokCollateData
from tokcollate.metrics import TokCollateMultilingualMetric, register_metric
from tokcollate.utils import get_vocabulary

from .tokcollate_metric import AggMode


@register_metric("pointwise_mutual_information")
@define(kw_only=True)
class PointwiseMutualInformationMetric(TokCollateMultilingualMetric):
    """Measures the average Pointwise Mutual Information (PMI) between token pairs in parallel sentences.

    PMI measures how much more or less likely two tokens are to co-occur in parallel sentences
    compared to what we'd expect if they were independent:

    PMI(token_src, token_tgt) = log(P(token_src, token_tgt) / (P(token_src) * P(token_tgt)))

    Higher PMI values indicate stronger associations between tokens in parallel sentences.

    Args:
        vocab_most_common (int): vocabulary cut-off (only the n most common entries are considered)
        min_cooccurrence (int): minimum co-occurrence count to consider a token pair (default: 1)
        aggregation (AggMode): how to aggregate PMI values across token pairs ("mean", "sum", "median")
    """

    vocab_most_common: int = field(validator=validators.optional(validators.instance_of(int)), default=None)
    min_cooccurrence: int = field(validator=validators.instance_of(int), default=1)
    aggregation: AggMode = field(converter=AggMode, default=AggMode.MEAN)

    def score(self, data: TokCollateData, system_label: str, src_lang: str, tgt_lang: str) -> float:
        text_src = data.get_system_text(system_label=system_label, language=src_lang)
        text_tgt = data.get_system_text(system_label=system_label, language=tgt_lang)

        # Get vocabularies for both languages
        vocab_src = get_vocabulary(text_src, self.vocab_most_common)
        vocab_tgt = get_vocabulary(text_tgt, self.vocab_most_common)

        # Compute PMI
        pmi_scores = self._compute_pmi(text_src, text_tgt, vocab_src, vocab_tgt)

        # Aggregate
        return self._aggregate_scores(pmi_scores)

    def score_batched(self, data: TokCollateData, system_label: str, languages: list[str]) -> np.ndarray:
        """Compute PMI for all language pairs in a batched manner."""
        res = np.zeros((len(languages), len(languages)))

        # Prepare each distinct language once for reuse across all pairs.
        vocabs = {}
        sentences = {}
        for lang in languages:
            if lang in vocabs:
                continue
            text = data.get_system_text(system_label=system_label, language=lang)
            vocabs[lang] = get_vocabulary(text, self.vocab_most_common)
            sentences[lang] = self._prepare_sentences(text, vocabs[lang])

        # PMI is symmetric; the zero-initialized diagonal remains unchanged.
        for i, src_lang in enumerate(languages):
            for j in range(i + 1, len(languages)):
                tgt_lang = languages[j]
                pmi_scores = self._compute_pmi_prepared(
                    sentences[src_lang], sentences[tgt_lang], vocabs[src_lang], vocabs[tgt_lang]
                )
                res[i, j] = res[j, i] = self._aggregate_scores(pmi_scores)

        return res

    def _compute_pmi(
        self, text_src: TextType, text_tgt: TextType, vocab_src: Counter, vocab_tgt: Counter
    ) -> list[float]:
        """Compute PMI scores for all co-occurring token pairs in parallel sentences.

        Args:
            text_src: Source language tokenized text (list of token lists)
            text_tgt: Target language tokenized text (list of token lists)
            vocab_src: Source vocabulary (Counter of tokens)
            vocab_tgt: Target vocabulary (Counter of tokens)

        Returns:
            List of PMI scores for all token pairs with sufficient co-occurrence
        """
        return self._compute_pmi_prepared(
            self._prepare_sentences(text_src, vocab_src),
            self._prepare_sentences(text_tgt, vocab_tgt),
            vocab_src,
            vocab_tgt,
        )

    @staticmethod
    def _prepare_sentences(text: TextType, vocab: Counter) -> list[set[str]]:
        """Keep the unique vocabulary tokens in each sentence."""
        return [{tok for tok in sentence if tok in vocab} for sentence in text]

    def _compute_pmi_prepared(
        self, text_src: list[set[str]], text_tgt: list[set[str]], vocab_src: Counter, vocab_tgt: Counter
    ) -> list[float]:
        """Compute PMI from vocabulary-filtered, deduplicated sentences."""
        cooccurrence = defaultdict(int)
        total_pairs = 0

        for src_tokens, tgt_tokens in zip(text_src, text_tgt, strict=False):
            total_pairs += len(src_tokens) * len(tgt_tokens)
            for src_tok in src_tokens:
                for tgt_tok in tgt_tokens:
                    cooccurrence[(src_tok, tgt_tok)] += 1

        if total_pairs == 0:
            return [0.0]

        # Preserve the total over all pairs before applying the threshold.
        counts = np.fromiter(
            (
                (count, vocab_src[src_tok], vocab_tgt[tgt_tok])
                for (src_tok, tgt_tok), count in cooccurrence.items()
                if count >= self.min_cooccurrence
            ),
            dtype=[("joint", np.float64), ("src", np.float64), ("tgt", np.float64)],
        )
        if counts.size == 0:
            return [0.0]

        total_src = sum(vocab_src.values())
        total_tgt = sum(vocab_tgt.values())
        if total_src == 0 or total_tgt == 0:
            err_msg = "division by zero"
            raise ZeroDivisionError(err_msg)

        p_src = counts["src"] / total_src
        p_tgt = counts["tgt"] / total_tgt
        valid = (p_src > 0) & (p_tgt > 0)
        if not np.any(valid):
            return [0.0]

        p_joint = counts["joint"][valid] / total_pairs
        return np.log2(p_joint / (p_src[valid] * p_tgt[valid])).tolist()
