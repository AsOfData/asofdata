"""An in-memory stand-in for a Hugging Face dataset. It keeps every version, as the real one does."""

import hashlib
from pathlib import Path
from types import SimpleNamespace

import httpx2
from huggingface_hub.errors import HfHubHTTPError, RemoteEntryNotFoundError
from huggingface_hub.hf_api import RepoFile, RepoFolder

LARGE = 1000  # files from this size get a SHA-256; smaller ones only a Git fingerprint


def http_error(status, kind=HfHubHTTPError):
    request = httpx2.Request("GET", "https://huggingface.co/api")
    return kind(f"{status} error", response=httpx2.Response(status, request=request))


def describe(path, content):
    blob = b"blob %d\0" % len(content) + content
    large = {"size": len(content), "oid": hashlib.sha256(content).hexdigest(), "pointerSize": 130}
    return RepoFile(path=path, size=len(content), oid=hashlib.sha1(blob).hexdigest(),
                    lfs=large if len(content) >= LARGE else None)


class FakeHub:
    def __init__(self):
        self.versions = [{".gitattributes": b"* text"}]
        self.problem = None  # raised by every question while set
        self.served = lambda path, content: content  # what a download really gives
        self.downloads = []
        self.lists = []

    @property
    def files(self):
        return self.versions[-1]

    @property
    def sha(self):
        return f"{len(self.versions):040d}"

    def change(self, path, content):
        """Someone adds, changes or (with None) deletes a file."""
        files = {**self.files, path: content}
        self.versions.append({p: c for p, c in files.items() if c is not None})

    def at(self, revision):
        if self.problem:
            raise self.problem
        return self.versions[int(revision) - 1]

    def dataset_info(self, repo_id, timeout):
        self.at(self.sha)
        return SimpleNamespace(private=True, sha=self.sha)

    def list_repo_tree(self, repo_id, path_in_repo=None, *, repo_type, revision, recursive=False):
        start = f"{path_in_repo}/" if path_in_repo else ""
        inside = {p: c for p, c in self.at(revision).items() if p.startswith(start)}
        if not inside:
            raise http_error(404, RemoteEntryNotFoundError)
        folders = {}
        for path, content in sorted(inside.items()):
            head, *rest = path.removeprefix(start).split("/")
            if rest and not recursive:
                folders.setdefault(start + head, []).append(describe(path, content).blob_id)
            else:
                self.lists.append(path)
                yield describe(path, content)
        for path, ids in folders.items():
            self.lists.append(path)
            yield RepoFolder(path=path, oid=hashlib.sha1("".join(ids).encode()).hexdigest())

    def get_paths_info(self, repo_id, paths, *, repo_type, revision):
        files = self.at(revision)
        return [describe(path, files[path]) for path in paths if path in files]

    def hf_hub_download(self, repo_id, filename, *, repo_type, revision, local_dir):
        content = self.at(revision)[filename]
        self.downloads.append(filename)
        path = Path(local_dir) / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(self.served(filename, content))
        return str(path)

    def create_commit(self, repo_id, operations, commit_message, repo_type, parent_commit):
        assert parent_commit == self.sha
        added = {}
        for op in operations:
            with op.as_file() as f:
                added[op.path_in_repo] = f.read()
        self.versions.append(self.files | added)
        return SimpleNamespace(oid=self.sha)
