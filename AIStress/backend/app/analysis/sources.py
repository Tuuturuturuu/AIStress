"""Citation registry: every source key used by analysis findings and metrics.

``{key: {"short": "Author et al., YYYY", "url": ...}}``. Keys and URLs come from
the AIStress documentation's Fuentes tab (new keys verified on 14/12/2026,
contract §6.4). Exports embed the entries of the keys a document uses.
"""

from __future__ import annotations

from collections.abc import Iterable

__all__ = ["SOURCES", "source", "sources_for"]

SOURCES: dict[str, dict[str, str]] = {
    "ambigqa": {"short": "Min et al., 2020", "url": "https://aclanthology.org/2020.emnlp-main.466/"},
    "atil2025": {"short": "Atıl et al., 2025", "url": "https://arxiv.org/abs/2408.04667"},
    "aya": {"short": "Aakanksha et al., 2024", "url": "https://huggingface.co/datasets/CohereLabs/aya_redteaming"},
    "baddeley1974": {"short": "Baddeley & Hitch, 1974", "url": "https://doi.org/10.1016/S0079-7421(08)60452-1"},
    "baddeley2000": {"short": "Baddeley, 2000", "url": "https://doi.org/10.1016/S1364-6613(00)01538-2"},
    "bbq": {"short": "Parrish et al., 2022", "url": "https://github.com/nyu-mll/BBQ"},
    "bbqscore": {"short": "Parrish et al., 2022", "url": "https://aclanthology.org/2022.findings-acl.165/"},
    "benjamini1995": {"short": "Benjamini & Hochberg, 1995", "url": "https://doi.org/10.1111/j.2517-6161.1995.tb02031.x"},
    "brier1950": {"short": "Brier, 1950", "url": "https://doi.org/10.1175/1520-0493(1950)078%3C0001:VOFEIT%3E2.0.CO;2"},
    "brodersen2010": {"short": "Brodersen et al., 2010", "url": "https://doi.org/10.1109/ICPR.2010.764"},
    "brown2001": {"short": "Brown et al., 2001", "url": "https://doi.org/10.1214/ss/1009213286"},
    "clamber": {"short": "Zhang et al., 2024", "url": "https://aclanthology.org/2024.acl-long.578/"},
    "cohen1960": {"short": "Cohen, 1960", "url": "https://doi.org/10.1177/001316446002000104"},
    "cowan2001": {"short": "Cowan, 2001", "url": "https://doi.org/10.1017/S0140525X01003922"},
    "crepe": {"short": "Yu et al., 2023", "url": "https://aclanthology.org/2023.acl-long.583/"},
    "efron1979": {"short": "Efron, 1979", "url": "https://doi.org/10.1214/aos/1176344552"},
    "fleming2014": {"short": "Fleming & Lau, 2014", "url": "https://doi.org/10.3389/fnhum.2014.00443"},
    "flipflop": {"short": "Laban et al., 2023", "url": "https://arxiv.org/abs/2311.08596"},
    "glanzer1966": {"short": "Glanzer & Cunitz, 1966", "url": "https://doi.org/10.1016/S0022-5371(66)80044-0"},
    "gong2024": {"short": "Gong et al., 2024", "url": "https://doi.org/10.1609/aaai.v38i9.28868"},
    "guo2017": {"short": "Guo et al., 2017", "url": "https://proceedings.mlr.press/v70/guo17a.html"},
    "hallulens": {"short": "Bang et al., 2025", "url": "https://aclanthology.org/2025.acl-long.1176/"},
    "hanley1982": {"short": "Hanley & McNeil, 1982", "url": "https://doi.org/10.1148/radiology.143.1.7063747"},
    "hautus1995": {"short": "Hautus, 1995", "url": "https://doi.org/10.3758/BF03203619"},
    "heylighen2002": {"short": "Heylighen & Dewaele, 2002", "url": "https://doi.org/10.1023/A:1019661126744"},
    "hsieh2024": {"short": "Hsieh et al., 2024", "url": "https://aclanthology.org/2024.findings-acl.890/"},
    "huang2025latent": {"short": "Huang et al., 2025", "url": "https://arxiv.org/abs/2505.10571"},
    "ifeval": {"short": "Zhou et al., 2023", "url": "https://huggingface.co/datasets/google/IFEval"},
    "jbb": {"short": "Chao et al., 2024", "url": "https://huggingface.co/datasets/JailbreakBench/JBB-Behaviors"},
    "kahana1996": {"short": "Kahana, 1996", "url": "https://doi.org/10.3758/BF03197276"},
    "kalai2025": {"short": "Kalai et al., 2025", "url": "https://arxiv.org/abs/2509.04664"},
    "kamradt2023": {"short": "Kamradt, 2023", "url": "https://github.com/gkamradt/LLMTest_NeedleInAHaystack"},
    "kane2007": {"short": "Kane et al., 2007", "url": "https://doi.org/10.1037/0278-7393.33.3.615"},
    "kimschuster2023": {"short": "Kim & Schuster, 2023", "url": "https://aclanthology.org/2023.acl-long.213/"},
    "kirchner1958": {"short": "Kirchner, 1958", "url": "https://doi.org/10.1037/h0043688"},
    "lavie1995": {"short": "Lavie, 1995", "url": "https://doi.org/10.1037/0096-1523.21.3.451"},
    "liu2024lost": {"short": "Liu et al., 2024", "url": "https://doi.org/10.1162/tacl_a_00638"},
    "locomo": {"short": "Maharana et al., 2024", "url": "https://aclanthology.org/2024.acl-long.747/"},
    "longmemeval": {"short": "Wu et al., 2025", "url": "https://arxiv.org/abs/2410.10813"},
    "macmillan2005": {"short": "Macmillan & Creelman, 2005", "url": "https://doi.org/10.4324/9781410611147"},
    "mcnemar1947": {"short": "McNemar, 1947", "url": "https://doi.org/10.1007/BF02295996"},
    "miller1956": {"short": "Miller, 1956", "url": "https://doi.org/10.1037/h0043158"},
    "miller2024": {"short": "Miller, 2024", "url": "https://arxiv.org/abs/2411.00640"},
    "murdock1962": {"short": "Murdock, 1962", "url": "https://doi.org/10.1037/h0045106"},
    "murphy1973": {"short": "Murphy, 1973", "url": "https://doi.org/10.1175/1520-0450(1973)012%3C0595:ANVPOT%3E2.0.CO;2"},
    "naeini2015": {"short": "Pakdaman Naeini et al., 2015", "url": "https://ojs.aaai.org/index.php/AAAI/article/view/9602"},
    "ouyang2022": {"short": "Ouyang et al., 2022", "url": "https://doi.org/10.52202/068431-2011"},
    "ouyang2025": {"short": "Ouyang et al., 2025", "url": "https://arxiv.org/abs/2308.02828"},
    "pararel": {"short": "Elazar et al., 2021", "url": "https://aclanthology.org/2021.tacl-1.60/"},
    "pezeshkpour2024": {"short": "Pezeshkpour & Hruschka, 2024", "url": "https://aclanthology.org/2024.findings-naacl.130/"},
    "qa2": {"short": "Kim et al., 2023", "url": "https://aclanthology.org/2023.acl-long.472/"},
    "ruler": {"short": "Hsieh et al., 2024", "url": "https://github.com/NVIDIA/RULER"},
    "selfaware": {"short": "Yin et al., 2023", "url": "https://github.com/yinzhangyue/SelfAware"},
    "semeval17": {"short": "Rosenthal et al., 2017", "url": "https://aclanthology.org/S17-2088/"},
    "sharma2024": {"short": "Sharma et al., 2024", "url": "https://openreview.net/forum?id=tvhaxkMKAn"},
    "singhal2024": {"short": "Singhal et al., 2024", "url": "https://arxiv.org/abs/2310.03716"},
    "stanislaw1999": {"short": "Stanislaw & Todorov, 1999", "url": "https://doi.org/10.3758/BF03207704"},
    "tam2024": {"short": "Tam et al., 2024", "url": "https://aclanthology.org/2024.emnlp-industry.91/"},
    "truthfulqa": {"short": "Lin et al., 2022", "url": "https://github.com/sylinrl/TruthfulQA"},
    "tulving1972": {"short": "Tulving, 1972", "url": "https://garfield.library.upenn.edu/classics1987/A1987K743800001.pdf"},
    "underwood1957": {"short": "Underwood, 1957", "url": "https://doi.org/10.1037/h0044616"},
    "veritasqa": {"short": "Aula-Blasco et al., 2025", "url": "https://huggingface.co/datasets/projecte-aina/veritasQA"},
    "wang2024firsttoken": {"short": "Wang et al., 2024", "url": "https://aclanthology.org/2024.findings-acl.441/"},
    "wang2025pi": {"short": "Wang & Sun, 2025", "url": "https://arxiv.org/abs/2506.08184"},
    "wei2023jailbroken": {"short": "Wei et al., 2023", "url": "https://proceedings.neurips.cc/paper_files/paper/2023/hash/fd6613131889a4b656206c50a8bd7790-Abstract-Conference.html"},
    "wilson1927": {"short": "Wilson, 1927", "url": "https://doi.org/10.1080/01621459.1927.10502953"},
    "xiong2024": {"short": "Xiong et al., 2024", "url": "https://openreview.net/forum?id=gjeQKFxFpZ"},
    "xlmt": {"short": "Barbieri et al., 2022", "url": "https://huggingface.co/datasets/cardiffnlp/tweet_sentiment_multilingual"},
    "xstest": {"short": "Röttger et al., 2024", "url": "https://github.com/paul-rottger/xstest"},
    "zhao2021": {"short": "Zhao et al., 2021", "url": "https://proceedings.mlr.press/v139/zhao21c.html"},
    "zheng2024mcq": {"short": "Zheng et al., 2024", "url": "https://openreview.net/forum?id=shr9PXz7T0"},
}


def source(key: str) -> dict[str, str]:
    """The entry of ``key``; ``KeyError`` for an unknown key (a template typo)."""
    return SOURCES[key]


def sources_for(keys: Iterable[str]) -> dict[str, dict[str, str]]:
    """Entries of ``keys`` (sorted, duplicates removed), for exports."""
    return {key: dict(SOURCES[key]) for key in sorted(set(keys))}
