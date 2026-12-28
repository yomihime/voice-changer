"""Read-only FAISS retrieval for the Official worker and its shared lanes."""
import numpy as np


class OfficialIndex:
    """Keep one searchable copy of a standard RVC IVF-Flat index."""

    def __init__(self, path):
        import faiss

        index = faiss.read_index(str(path))
        if not index.is_trained or not index.ntotal:
            raise ValueError("Expected a populated RVC index")
        self.index = index
        self._params = None
        if (type(index) is faiss.IndexIVFFlat and index.metric_type == faiss.METRIC_L2
                and hasattr(index, "reconstruct_batch")):
            # Build before publishing the handle. No worker may change the
            # shared direct map, nprobe or query buffers during inference.
            if index.direct_map.type == faiss.DirectMap.NoMap:
                try:
                    index.make_direct_map()
                except RuntimeError:
                    # Some indexes have arbitrary IDs rather than row numbers.
                    # A failed make_direct_map can leave a partial array.
                    index.set_direct_map_type(faiss.DirectMap.Hashtable)
            self._params = getattr(faiss, "SearchParametersIVF", None)
            self._matrix = None
        else:
            self._matrix = index.reconstruct_n(0, index.ntotal)

    def _search(self, query):
        index = self.index
        distance, ids = index.search(query, 8)
        if self._params is not None and (ids[:, -1] < 0).any():
            # FAISS pads short lists with -1. Only expand the search for
            # those frames, with a bounded, per-call probe budget.
            probes = index.nprobe
            for target in (2, 4, 8):
                target = min(target, index.nlist)
                if target <= probes:
                    continue
                missing = ids[:, -1] < 0
                if not missing.any():
                    break
                params = self._params()
                params.nprobe = probes = target
                distance[missing], ids[missing] = index.search(query[missing], 8, params=params)
        return distance, ids

    def retrieve(self, query):
        """Keep upstream weights for ordinary hits and isolate sparse rows."""
        distance, ids = self._search(query)
        valid = (ids >= 0) & np.isfinite(distance)
        if self._matrix is not None:
            valid &= ids < len(self._matrix)
        available = valid.any(axis=1)
        if not available.any():
            return None
        # Never pass -1 to reconstruct_batch or use it as a NumPy subscript.
        if not valid.all():
            first = ids[valid][0]
            ids = np.where(valid, ids, first)
        if self._matrix is None:
            rows = self.index.reconstruct_batch(ids.reshape(-1)).reshape(*ids.shape, -1)
        else:
            rows = self._matrix[ids]

        # Preserve operation order for normal hits. A zero L2 distance is an
        # exact match. Split its mass among ties instead of producing inf/inf.
        with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
            weight = np.square(1 / distance)
            weight[~valid] = 0
            total = weight.sum(axis=1, keepdims=True)
        special = (~np.isfinite(total) | (total == 0)).ravel()
        if special.any():
            # Normalize problematic rows in float64 only. An unreachable
            # frame falls back to its input, never to a different speaker.
            d = np.abs(distance[special]).astype(np.float64)
            d[~valid[special]] = np.inf
            best = d.min(axis=1, keepdims=True)
            with np.errstate(invalid="ignore", divide="ignore"):
                weight[special] = np.where(best == 0, d == 0, np.square(best / d))
            weight[~available] = 0
            total = weight.sum(axis=1, keepdims=True)
            total[~available] = 1
        weight /= total
        features = np.sum(rows * weight[:, :, None], axis=1)
        features[~available] = query[~available]
        return features
