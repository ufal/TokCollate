from collections import Counter

import numpy as np
from attrs import define, field, validators
from scipy.sparse import csr_matrix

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
        matrices = {}
        for lang in languages:
            if lang in vocabs:
                continue
            text = data.get_system_text(system_label=system_label, language=lang)
            vocabs[lang] = get_vocabulary(text, self.vocab_most_common)
            sentences = self._prepare_sentences(text, vocabs[lang])
            matrices[lang] = self._prepare_matrix(sentences, vocabs[lang])

        # PMI is symmetric; the zero-initialized diagonal remains unchanged.
        for i, src_lang in enumerate(languages):
            for j in range(i + 1, len(languages)):
                tgt_lang = languages[j]
                pmi_scores = self._compute_pmi_prepared(
                    matrices[src_lang], matrices[tgt_lang], vocabs[src_lang], vocabs[tgt_lang]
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
            self._prepare_matrix(self._prepare_sentences(text_src, vocab_src), vocab_src),
            self._prepare_matrix(self._prepare_sentences(text_tgt, vocab_tgt), vocab_tgt),
            vocab_src,
            vocab_tgt,
        )

    @staticmethod
    def _prepare_sentences(text: TextType, vocab: Counter) -> list[set[str]]:
        """Keep the unique vocabulary tokens in each sentence."""
        return [{tok for tok in sentence if tok in vocab} for sentence in text]

    @staticmethod
    def _prepare_matrix(sentences: list[set[str]], vocab: Counter) -> csr_matrix:
        """Build a sentence-by-token incidence matrix with integer counts."""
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

    def _compute_pmi_prepared(
        self, text_src: csr_matrix, text_tgt: csr_matrix, vocab_src: Counter, vocab_tgt: Counter
    ) -> list[float]:
        """Compute PMI using sparse sentence-token co-occurrence counts."""
        n_sentences = min(text_src.shape[0], text_tgt.shape[0])
        text_src = text_src[:n_sentences]
        text_tgt = text_tgt[:n_sentences]
        total_pairs = sum(
            int(src_len) * int(tgt_len)
            for src_len, tgt_len in zip(np.diff(text_src.indptr), np.diff(text_tgt.indptr), strict=True)
        )
        if total_pairs == 0:
            return [0.0]

        cooccurrence = (text_src.T @ text_tgt).tocoo()
        keep = cooccurrence.data >= self.min_cooccurrence
        if not np.any(keep):
            return [0.0]

        total_src = sum(vocab_src.values())
        total_tgt = sum(vocab_tgt.values())
        if total_src == 0 or total_tgt == 0:
            err_msg = "division by zero"
            raise ZeroDivisionError(err_msg)

        src_counts = np.fromiter(vocab_src.values(), dtype=np.float64)
        tgt_counts = np.fromiter(vocab_tgt.values(), dtype=np.float64)
        p_src = src_counts[cooccurrence.row[keep]] / total_src
        p_tgt = tgt_counts[cooccurrence.col[keep]] / total_tgt
        valid = (p_src > 0) & (p_tgt > 0)
        if not np.any(valid):
            return [0.0]

        p_joint = cooccurrence.data[keep][valid] / total_pairs
        return np.log2(p_joint / (p_src[valid] * p_tgt[valid])).tolist()
