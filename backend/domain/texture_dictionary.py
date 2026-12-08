import hashlib
import threading

import numpy as np
from sklearn.decomposition import DictionaryLearning

from domain.grid import split

_CACHE_LOCK = threading.Lock()
_DICTIONARY_CACHE: dict[str, "CellDictionary"] = {}


def reference_fingerprint(reference) -> str:
    arr = np.asarray(reference, dtype=np.float64)
    digest = hashlib.sha256(arr.tobytes())
    digest.update(f":{arr.shape}:{arr.dtype}".encode())
    return digest.hexdigest()


class CellDictionary:
    """按同一纸材的历史好格训练一次的四原子字典，可跨扫描复用。

    字典学习（150 次 CD 迭代）是单张判分的主要开销；一个班次 120 张扫描共享
    同一参考格集合，复用拟合模型后整批判分才能落在 6 秒内。
    """

    def __init__(self, reference, *, n_components=4, alpha=0.08,
                 max_iter=150, seed=70):
        self.reference = np.asarray(reference, dtype=float)
        self.model = DictionaryLearning(
            n_components=n_components,
            alpha=alpha,
            max_iter=max_iter,
            fit_algorithm="cd",
            transform_algorithm="omp",
            transform_n_nonzero_coefs=1,
            random_state=seed,
        )
        self.model.fit(self.reference)

    def evaluate(self, scan, transfer_min, reconstruction_max):
        cells = np.asarray(split(scan), dtype=float)
        rebuilt = self.model.transform(cells) @ self.model.components_
        residuals = (
            np.linalg.norm(cells - rebuilt, axis=1)
            / np.maximum(0.001, np.linalg.norm(cells, axis=1))
        )
        means = cells.mean(axis=1)
        kinds = []
        for cell, (error, mean) in enumerate(zip(residuals, means, strict=True)):
            state = "feasible"
            if mean < transfer_min:
                state = "weak_transfer"
            elif error > reconstruction_max:
                state = "structure_loss"
            kinds.append((cell, float(error), float(mean), state))
        return kinds


def get_dictionary(reference) -> CellDictionary:
    key = reference_fingerprint(reference)
    with _CACHE_LOCK:
        grader = _DICTIONARY_CACHE.get(key)
        if grader is None:
            grader = CellDictionary(reference)
            _DICTIONARY_CACHE[key] = grader
        return grader


def clear_cache() -> None:
    """测试或参考格更新后释放缓存。"""
    with _CACHE_LOCK:
        _DICTIONARY_CACHE.clear()


def score(reference, scan, setup):
    """原始色调上的九格判分（不做光照校准），保留给既有调用与直接数值校验。"""
    return get_dictionary(reference).evaluate(
        scan, setup["transfer_min"], setup["reconstruction_max"]
    )
