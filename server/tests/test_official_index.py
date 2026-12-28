"""The Official worker only reconstructs matched IVF-Flat vectors."""
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import patch

import faiss
import numpy as np

from voice_changer.RVC.backend.official_index import OfficialIndex
from voice_changer.RVC.backend.upstream_loader import load_upstream_module


def ivf():
    centres = np.array([[0., 0.], [10., 0.], [20., 0.], [30., 0.]], np.float32)
    quantizer = faiss.IndexFlatL2(2)
    quantizer.add(centres)
    return faiss.IndexIVFFlat(quantizer, 2, len(centres))


def load(index):
    with patch.object(faiss, "read_index", return_value=index):
        return OfficialIndex("fixture.index")


class Retrieval(unittest.TestCase):
    def setUp(self):
        self.values = np.array([[0., 1.], [10., 2.], [20., 1.], [20., 2.]] +
                               [[30., k * .2] for k in range(11)], np.float32)
        self.queries = np.array([[30., .55], [.75, .5], [10., 1.5]], np.float32)

    def test_targeted_retry_does_not_reorder_dense_frames_or_change_other_lanes(self):
        index = ivf()
        index.add(self.values)
        before, first = index.search(self.queries, 8)
        self.assertTrue((first[0] >= 0).all())
        self.assertTrue((first[1:, -1] == -1).all())
        with patch.object(index, "reconstruct_n", side_effect=AssertionError("unexpected full copy")):
            shared = load(index)
            self.assertIsNone(shared._matrix)
            d, ids = shared._search(self.queries)
            self.assertTrue((ids >= 0).all())
            self.assertEqual(d[0].tobytes(), before[0].tobytes())
            self.assertEqual(ids[0].tobytes(), first[0].tobytes())
            weights = np.square(1 / d)
            weights /= weights.sum(1, keepdims=True)
            reference = np.sum(self.values[ids] * weights[:, :, None], axis=1)
            with ThreadPoolExecutor(max_workers=2) as pool:
                for result in pool.map(shared.retrieve, [self.queries] * 8):
                    self.assertEqual(reference.tobytes(), result.tobytes())
            self.assertEqual(index.nprobe, 1)

    def test_sparse_rows_and_exact_ties_never_use_padding_or_generate_nan(self):
        for index in (ivf(), faiss.IndexFlatL2(2)):
            index.add(np.array([[0., 0.], [0., 0.], [0., 2.]], np.float32))
            retriever = load(index)
            features = retriever.retrieve(np.array([[0., 0.], [0., 1.]], np.float32))
            self.assertTrue(np.isfinite(features).all())
            np.testing.assert_allclose(features, [[0., 0.], [0., 2/3]])
            self.assertEqual(retriever._matrix is None, isinstance(index, faiss.IndexIVFFlat))

    def test_extreme_finite_distances_are_normalized_without_overflow(self):
        index = ivf()
        index.add(self.values)
        resolver = load(index)
        ids = np.tile(np.arange(8, dtype=np.int64), (3, 1))
        distances = np.broadcast_to(np.array([1e-19, 1e-27, 1e29], np.float32)[:, None], ids.shape)
        with np.errstate(over="raise", invalid="raise"), patch.object(
                index, "search", return_value=(distances, ids)):
            got = resolver.retrieve(self.queries)
        expected = np.tile(self.values[:8].mean(0), (3, 1))
        np.testing.assert_allclose(got, expected)

    def test_no_match_does_not_destroy_sibling_frames(self):
        index = ivf()
        index.add(self.values)
        features = load(index)
        features._params = None  # no per-search options in this binding
        inputs = np.array([[0., 0.], [99., 1.]], np.float32)
        missing = np.full((2, 8), -1, dtype=np.int64)
        missing[0, 0] = 0
        with patch.object(index, "search", return_value=(np.ones((2, 8), np.float32), missing)):
            np.testing.assert_array_equal(features.retrieve(inputs), [[0., 1.], [99., 1.]])
            missing.fill(-1)
            self.assertIsNone(features.retrieve(inputs))

    def test_non_contiguous_ivf_ids_are_keys_not_matrix_offsets(self):
        index = ivf()
        index.add_with_ids(self.values, np.arange(len(self.values), dtype=np.int64) + 100)
        got = load(index).retrieve(self.values[:2])
        np.testing.assert_array_equal(got, self.values[:2])

    def test_failed_load_is_atomic_and_reenabling_does_not_reload(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        rvc = load_upstream_module("infer.rtrvc").RVC
        engine = rvc.__new__(rvc)
        loader = Mock(side_effect=[ValueError("not ready"), object()])
        engine.config = SimpleNamespace(load_index=loader)
        engine.index_path, engine.index_rate = "local.index", 0.
        with self.assertRaisesRegex(ValueError, "not ready"):
            engine.change_index_rate(.5)
        self.assertFalse(hasattr(engine, "index"))
        self.assertEqual(engine.index_rate, 0.)
        engine.change_index_rate(.5)
        first = engine.index
        engine.change_index_rate(0.)
        engine.change_index_rate(.3)
        self.assertIs(first, engine.index)
        self.assertEqual(engine.index_rate, .3)
        self.assertEqual(loader.call_count, 2)
        with self.assertRaisesRegex(ValueError, "populated"):
            load(ivf())
