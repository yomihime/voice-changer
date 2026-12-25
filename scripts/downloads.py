"""Fetch pinned objects into a private cache. Only explicit installs allow HTTPS."""
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import file_digest, sha256
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import shutil
from threading import Event
import tempfile
import time
from urllib.parse import unquote, urljoin, urlsplit
import zipfile

import httpx

if __package__:
    from . import download_sources as sources, offline, offline_tools
else:
    import download_sources as sources
    import offline
    import offline_tools


@dataclass(frozen=True)
class Artifact:
    size: int
    digest: str
    sources: tuple[str, ...]
    wheel: str = ""
    label: str = ""

    def __post_init__(self):
        if (type(self.size) is not int or self.size <= 0
                or not re.fullmatch(r"[0-9a-f]{64}", self.digest)):
            raise ValueError("Invalid artifact size or SHA-256")

    def cache_path(self, data):
        return data / "cache" / "downloads" / self.digest


def _check_path(data, path):
    current = data
    for name in path.relative_to(data).parts:
        current /= name
        if not offline._plain(current, optional=True):
            break


def _valid(path, digest, size=None):
    info = offline._plain(path, optional=True)
    if not info or not path.is_file() or (size is not None and info.st_size != size):
        return False
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest() == digest


def _publish(path, chunks, digest, size):
    """Never truncate an existing object on transfer or verification failure."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = tempfile.NamedTemporaryFile(dir=path.parent, suffix=".partial", delete=False)
    partial = Path(temp.name)
    try:
        checksum = sha256()
        with temp:
            remaining = size
            for chunk in chunks:
                remaining -= len(chunk)
                if remaining < 0:
                    raise ValueError("Resource larger than declared")
                checksum.update(chunk)
                temp.write(chunk)
            if remaining or checksum.hexdigest() != digest:
                raise ValueError("Resource size or SHA-256 mismatch")
            temp.flush()
            os.fsync(temp.fileno())
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)


class Cancelled(Exception):
    """A user stopped this transfer. Only a new request may resume it."""


class Transfer:
    def __init__(self):
        self.cancelled = Event()
        self.progress = (0, 0)

    def event(self, stage, item):
        """Optional progress sink for callers with a UI."""

    def check(self):
        if self.cancelled.is_set():
            raise Cancelled("Download cancelled")


class _Transient(Exception):
    pass


class _RangeRejected(_Transient):
    pass


@contextmanager
def _response(client, url, *, resume=None, transfer=None):
    # GitHub assets can redirect to a short-lived signed URL. Do not log it.
    for _ in range(6):
        dest = urlsplit(url)
        if dest.scheme != "https" or not dest.hostname or dest.username is not None:
            raise ValueError("Only HTTPS resource URLs without credentials are supported")
        if transfer:
            transfer.check()
        headers = {"Accept-Encoding": "identity"}
        if resume:
            headers.update({"Range": f"bytes={resume[0]}-", "If-Range": resume[1]})
        with client.stream("GET", url, headers=headers,
                           follow_redirects=False) as response:
            if response.is_redirect and "location" in response.headers:
                url = urljoin(url, response.headers["location"])
                continue
            if resume and response.status_code == 416:
                raise _RangeRejected("HTTP 416")
            if response.status_code in (408, 429, 500, 502, 503, 504):
                raise _Transient(f"HTTP {response.status_code}")
            if response.status_code != 200 and not (resume and response.status_code == 206):
                raise ValueError(f"Resource unavailable (HTTP {response.status_code})")
            if response.headers.get("content-encoding", "identity").lower() != "identity":
                raise ValueError("Expected unencoded resource bytes")
            yield response
            return
    raise ValueError("Too many resource redirects")


class _WheelLinks(HTMLParser):
    def __init__(self, filename):
        super().__init__()
        self.filename = filename
        self.href = None

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href")
            if href and unquote(urlsplit(href).path.rsplit("/", 1)[-1]) == self.filename:
                self.href = href


def _wheel_url(client, index, filename, transfer=None):
    parser = _WheelLinks(filename)
    with _response(client, index, transfer=transfer) as response:
        body = bytearray()
        for block in response.iter_bytes(chunk_size=65536):
            if transfer:
                transfer.check()
            body.extend(block)
            if len(body) > 16 * 1024**2:
                raise ValueError("Package index exceeds size limit")
        parser.feed(body.decode("utf-8", errors="replace"))
        if not parser.href:
            raise ValueError("Pinned wheel missing from this source")
        return urljoin(str(response.url), parser.href).split("#")[0]


def _download(client, url, path, asset, transfer):
    """Resume only a verified range of the same strong ETag. Never persist signed URLs."""
    transfer.check()
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".part")
    tag = path.with_suffix(".etag")
    info = offline._plain(partial, optional=True)
    tag_info = offline._plain(tag, optional=True)
    resume = None
    if info and tag_info and 0 < info.st_size < asset.size and tag_info.st_size <= 256:
        value = tag.read_text("ascii")
        if re.fullmatch(r'"[!#-~]{1,254}"', value) and info.st_nlink == 1:
            resume = (info.st_size, value)
    if shutil.disk_usage(path.parent).free < asset.size - (resume[0] if resume else 0):
        raise OSError("Insufficient free space for download")
    with _response(client, url, resume=resume, transfer=transfer) as response:
        etag = response.headers.get("etag", "")
        if response.status_code == 206:
            offset, previous = resume
            expected = f"bytes {offset}-{asset.size - 1}/{asset.size}"
            if etag != previous or response.headers.get("content-range") != expected:
                tag.unlink(missing_ok=True)
                raise ValueError("Resource changed or invalid byte range")
        else:
            offset = 0
            if resume and shutil.disk_usage(path.parent).free < asset.size:
                raise OSError("Insufficient free space to restart download")
        if int(response.headers.get("content-length", asset.size - offset)) != asset.size - offset:
            raise ValueError("Unexpected resource length")
        if not offset:
            partial.unlink(missing_ok=True)
            tag.unlink(missing_ok=True)
            if re.fullmatch(r'"[!#-~]{1,254}"', etag):
                offline._write(tag, etag.encode("ascii"))
        try:
            transfer.progress = (offset, asset.size)
            with partial.open("ab" if offset else "xb") as stream:
                for chunk in response.iter_bytes(chunk_size=256 * 1024):
                    transfer.check()
                    offset += len(chunk)
                    if offset > asset.size:
                        raise ValueError("Resource larger than declared")
                    stream.write(chunk)
                    transfer.progress = (offset, asset.size)
                stream.flush()
                os.fsync(stream.fileno())
            if offset != asset.size or not _valid(partial, asset.digest, asset.size):
                raise ValueError("Resource size or SHA-256 mismatch")
            transfer.check()
            partial.replace(path)
            tag.unlink(missing_ok=True)
        finally:
            if not tag.exists() or offset >= asset.size:
                partial.unlink(missing_ok=True)
                tag.unlink(missing_ok=True)


def acquire(data, asset, *, online=False, archive=None, network=None, transfer=None):
    """Caller serializes cache writers. Mirrors share exactly one size and digest."""
    transfer = transfer or Transfer()
    transfer.check()
    path = asset.cache_path(data)
    _check_path(data, path)
    if archive is not None:
        offline._plain(archive)
        if path.exists() and path.samefile(archive):
            if not _valid(path, asset.digest, asset.size):
                raise ValueError("Cached resource size or SHA-256 mismatch")
            return path, "cache"
        with archive.open("rb") as stream:
            _publish(path, iter(lambda: stream.read(256 * 1024), b""), asset.digest, asset.size)
        return path, "archive"
    if _valid(path, asset.digest, asset.size):
        return path, "cache"
    if not online:
        raise ValueError("No verified cache entry. Supply --archive or explicitly allow --online.")

    reason = "No registered source"
    network = network or sources.load(data)
    with httpx.Client(timeout=httpx.Timeout(30, connect=10), **network.client_options()) as client:
        for index, source in enumerate(asset.sources):
            if index:
                transfer.check()
                # Validators are scoped to one origin/path, even for identical bytes.
                path.with_suffix(".etag").unlink(missing_ok=True)
                transfer.event("retry", f"{asset.label or asset.wheel or 'artifact'} (source {index+1}/{len(asset.sources)})")
            for attempt in range(2):
                try:
                    transfer.check()
                    if asset.wheel:
                        transfer.event("index", asset.wheel)
                    url = _wheel_url(client, source, asset.wheel, transfer) if asset.wheel else source
                    transfer.event("download", f"{asset.label or asset.wheel or 'artifact'} ({asset.size:,} B)")
                    _download(client, url, path, asset, transfer)
                    return path, "download"
                except (httpx.TransportError, _Transient) as exc:
                    if isinstance(exc, _RangeRejected):
                        # A stale range must not make every future click fail with 416.
                        path.with_suffix(".etag").unlink(missing_ok=True)
                    reason = str(exc) if isinstance(exc, _Transient) else type(exc).__name__
                    if not attempt:
                        transfer.event("retry", f"{asset.label or asset.wheel or 'artifact'} ({reason})")
                        time.sleep(.5)
                except ValueError as exc:
                    reason = str(exc)
                    break
    raise RuntimeError(f"Unable to acquire verified resource: {reason}")


def resource_plan(data, name):
    """Only the launcher's own catalog can name a remote file or destination."""
    registry = json.loads(Path(__file__).with_name("runtime-versions.json").read_bytes())["vcc_resources"]
    if name not in registry or name not in offline.status(data)["resources"] or not re.fullmatch(r"(?:[\w.-]+\.(?:pt|onnx)|rvc-upstream-hubert-base/(?:config\.json|preprocessor_config\.json|pytorch_model\.bin))", name):
        raise ValueError("Resource is not required by the installed engine or has no trusted source")
    pin = registry[name]
    asset = Artifact(pin["size"], pin["sha256"], (pin["url"],))
    target = data / "resources/pretrain" / name
    _check_path(data, target)
    _check_path(data, asset.cache_path(data))
    if target.exists() and not _valid(target, asset.digest, asset.size):
        raise ValueError("Existing resource differs. Move it aside before installing a replacement.")
    cached = _valid(asset.cache_path(data), asset.digest, asset.size)
    return dict(name=name, path=str(target), **pin, installed=target.exists(), cached=cached,
                download_bytes=0 if cached or target.exists() else asset.size)


def resource_plans(data, names):
    if not names or len(names) != len(set(names)):
        raise ValueError("Choose each weight once")
    return [resource_plan(data, name) for name in names]


def install_resources(data, names, *, online=False, network=None, transfer=None, archive=None):
    """Resolve the entire user selection under one lease. Keep completed files on retry."""
    if archive is not None and len(names) != 1:
        raise ValueError("Import one local weight at a time")
    with offline.lock(data):
        plans = resource_plans(data, names)
        results = []
        progress = transfer or Transfer()
        for i, plan in enumerate(plans, 1):
            progress.check()
            label = f"{i}/{len(plans)}  {plan['name']}"
            progress.progress = (0, plan["size"])
            progress.event("prepare", label)
            try:
                results.append(_install_weight(data, plan, online, network, progress, archive, label))
            except RuntimeError as exc:
                raise RuntimeError(f"{label}: {exc}") from exc
            progress.progress = (plan["size"], plan["size"])
            progress.event("verified", label)
        return results


def install_resource(data, name, **options):
    return install_resources(data, [name], **options)[0]


def _install_weight(data, plan, online, network, progress, archive, label):
    if plan["installed"]:
        return dict(plan, source="installed")
    asset = Artifact(plan["size"], plan["sha256"], (plan["url"], *plan.get("mirrors", ())), label=label)
    path, source = acquire(data, asset, online=online, network=network,
                           transfer=progress, archive=archive)
    progress.event("verify", label)
    target = Path(plan["path"])
    _check_path(data, target)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Copy before publishing. Changes to the user's copy cannot corrupt the cache.
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        staging = Path(folder) / target.name
        with path.open("rb") as stream:
            _publish(staging, iter(lambda: stream.read(256 * 1024), b""), asset.digest, asset.size)
        progress.check()
        if os.name == "nt":
            staging.rename(target)  # Windows rejects an existing destination.
        else:
            os.link(staging, target)
    return dict(plan, installed=True, cached=True, download_bytes=0, source=source)


def _uv():
    pin = offline_tools.uv_pin()
    return pin, Artifact(pin["size"], pin["sha256"], (pin["url"],))


def python_archive(network):
    versions = json.loads(Path(__file__).with_name("runtime-versions.json").read_bytes())
    pin = versions["python_archive"]
    if versions["python"] != offline_tools.PYTHON:
        raise ValueError("Unsupported Python version")
    return Artifact(pin["size"], pin["sha256"], (network.release_url("python", pin["url"]),))


def locked_wheel(network, lock, filename, size, digest):
    """Fetch exactly the requested wheel. Never resolve a package version from a mirror."""
    if not re.fullmatch(r"[A-Za-z0-9_.+]+-[A-Za-z0-9_.+]+-[A-Za-z0-9_.+-]+\.whl", filename):
        raise ValueError("Expected a wheel filename")
    project, version, _ = filename.split("-", 2)
    project = re.sub(r"[._]+", "-", project.lower())
    if digest not in offline_tools.locked_hashes(lock).get((project, version), set()):
        raise ValueError("Wheel version or SHA-256 not present in dependency lock")
    return Artifact(size, digest, (wheel_index(network, project, version),), filename)


def wheel_index(network, project, version):
    """Use the same registry for individual files and launcher-owned recipes."""
    if project in ("torch", "torchvision", "torchaudio") and "+cu" in version:
        versions = json.loads(Path(__file__).with_name("runtime-versions.json").read_bytes())
        base = versions["torch_index"].rstrip("/") + "/"
        if not base.endswith("/" + version.partition("+")[2] + "/"):
            raise ValueError("No matching CUDA package source")
    else:
        base = sources.PYPI[network.pypi]
    return base + project + "/"


def uv_plan(root, data, network=None):
    pin, asset = _uv()
    network = network or sources.load(data)
    target = offline_tools.managed_uv(data)
    _check_path(data, target)
    cache = asset.cache_path(data)
    _check_path(data, cache)
    preferred = next((p for p in offline_tools.managed_paths(root)["uv"] if p.is_file()), None)
    path = preferred or target
    return dict(name="uv", version=pin["version"], path=str(path), bundled=preferred is not None,
                installed=_valid(path, pin["exe_sha256"]), cached=_valid(cache, asset.digest, asset.size),
                size=asset.size, sha256=asset.digest, url=network.release_url("uv", pin["url"]),
                source_id=network.uv, mode=network.mode)


def install_uv(root, data, *, online=False, archive=None, network=None, transfer=None):
    network = network or sources.load(data)
    with offline.lock(data):
        plan = uv_plan(root, data, network)
        if plan["installed"]:
            return dict(plan, source="installed")
        if plan["bundled"]:
            raise ValueError("Bundled uv differs from the pinned build. Check the launcher directory.")
        pin, asset = _uv()
        selected = Artifact(asset.size, asset.digest, (plan["url"],))
        path, source = acquire(data, selected, online=online, archive=archive, network=network, transfer=transfer)
        if transfer:
            transfer.check()
        target = offline_tools.managed_uv(data)
        with zipfile.ZipFile(path) as bundle:
            members = [entry for entry in bundle.infolist() if entry.filename == "uv.exe"]
            if len(members) != 1 or not 0 < members[0].file_size <= 128 * 1024**2:
                raise ValueError("Expected a single uv.exe in the verified archive")
            with bundle.open(members[0]) as stream:
                _publish(target, iter(lambda: stream.read(256 * 1024), b""),
                         pin["exe_sha256"], members[0].file_size)
        return dict(plan, source=source, cached=True, installed=True)
