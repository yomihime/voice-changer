# VCClient runtime adapter patch

This file lists the differences between the extracted runtime and the pinned
RVC sources. The original authors retain copyright under the upstream MIT license.

The corresponding machine-applicable patch is
`0001-vcclient-runtime-adapter.patch`. Its source paths and hashes are pinned in
`../vendor-manifest.json`; both files are regenerated and reviewed together.

Files changed from upstream commit `81eed5e8f68b6bed1789f682fe78cdd324495afc`:

- `infer/rtrvc.py`: **keep** package-relative imports, explicit `hubert_path`
  and `rmvpe_path`, selected `speaker_id`, and constructor error propagation.
  The host supplies `load_index` for the Official Worker. Its adapter reconstructs
  selected L2 IVF-Flat rows, retries incomplete rows with per-query search
  parameters, and reuses the handle when the user enables retrieval again.
  Eight ordinary hits use the original weighting and feature blend. Tied exact
  hits are averaged. Frames without matches retain their input features.
- `infer/hubert.py`: accept an explicit local Transformers model directory.
- `infer/rmvpe.py`, `infer/fcpe.py`, `infer/module/*.py`, `i18n/i18n.py`: use
  package-relative imports; resolve locale resources relative to the vendored
  module instead of the process working directory.
- package `__init__.py` files: allow loading under the private
  `vcclient_official_rvc` namespace.
- `tools/cuda_graph.py`: **keep** the per-device capability and enabled state,
  backend teardown, and eager fallback.

Why the retained items are required: upstream assumes its repository is the
process working directory, uses generic top-level packages named `infer` and
`tools`, hard-codes runtime asset paths, and fixes realtime speaker id to zero.
The Official backend does not expose a realtime `protect` setting. Its retrieval
adapter lives in `server/voice_changer/RVC/backend/official_index.py` and does
not change the index file or the probe count shared by other sessions.

Removal condition for retained items: delete each item when upstream provides
an embeddable Python package with explicit resource paths, realtime speaker
selection, device-scoped CUDA Graph lifecycle, safe sparse retrieval, and proper
error propagation.
