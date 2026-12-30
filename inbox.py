"""Opt-in, local review returns. The operator trusts the writer of the private inbox."""

import json
import os
import stat
from pathlib import Path

import review_packet
from runqueue import require


MAX_BYTES = 4 * 1024 * 1024


def _identity(info):
    return info.st_dev, info.st_ino


def _directory(info):
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid()
            and stat.S_IMODE(info.st_mode) == 0o700,
            "Review inbox must be a private directory owned by this user (0700), not a link.")


def _contains(parent, child):
    # samefile also protects case-insensitive filesystems with different spellings.
    return parent.samefile(child) or any(parent.samefile(base) for base in child.parents)


def validate(directory, projects):
    """Validate every workspace, even projects later in this manifest."""
    require(os.name == "posix", "A private review inbox requires POSIX directory handles.")
    path = Path(directory).expanduser()
    original = path.lstat()
    _directory(original)
    # Reject links through an actor-controlled ancestor as well as the final
    # component. macOS has protected system aliases such as /var -> /private/var.
    for parent in path.absolute().parents:
        info = parent.lstat()
        if stat.S_ISLNK(info.st_mode):
            base = parent.parent.stat()
            require(info.st_uid == base.st_uid == 0 and not base.st_mode & 0o022,
                    "Do not place the review inbox under a symlink.")
    try:
        resolved = path.resolve(strict=True)
        for spec in projects.values():
            work = Path(spec["workspace"]).resolve(strict=True)
            require(work.is_dir() and not _contains(work, resolved) and not _contains(resolved, work),
                    "Keep the review inbox separate from every execution workspace.")
    except RuntimeError as error:
        raise ValueError("Cannot resolve review inbox or workspace.") from error
    require(_identity(original) == _identity(resolved.lstat()), "Review inbox changed during validation.")
    return resolved


def _snapshot(info):
    require(stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o600
            and info.st_uid == os.geteuid() and info.st_nlink == 1,
            "Expected a private regular receipt owned by this user (0600), with no links.")
    require(info.st_size <= MAX_BYTES, "Review receipt exceeds 4 MiB.")
    return _identity(info), info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _read(fd, name):
    try:
        before = _snapshot(os.stat(name, dir_fd=fd, follow_symlinks=False))
    except FileNotFoundError:
        return None
    handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(handle, "rb") as stream:
        require(_snapshot(os.fstat(handle)) == before, "Review receipt replaced before opening.")
        data = stream.read(MAX_BYTES + 1)
        require(len(data) == before[1] and _snapshot(os.fstat(handle)) == before,
                "Review receipt changed while reading.")
    try:
        obj = json.loads(data.decode("utf-8"), object_pairs_hook=review_packet._unique_fields)
    except (ValueError, RecursionError) as error:
        raise ValueError("Invalid review receipt JSON.") from error
    return obj, before


def collect(db, directory, projects, project, *, identity=None):
    """Import only the current packet, without consuming or modifying the sender's file."""
    path = validate(directory, projects)
    require(project in projects, "Review project is outside this manifest.")
    expected = review_packet.make_packet(db, project)
    name = expected["packet_id"].removeprefix("sha256:") + ".json"
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        held = os.fstat(fd)
        _directory(held)
        require(identity is None or identity == _identity(held), "Review inbox replaced while waiting.")
        require(_identity(path.lstat()) == _identity(held), "Review inbox replaced while opening.")
        result = _read(fd, name)
        if result is None:
            return dict(pending=True, filename=name)
        obj, before = result
        require(isinstance(obj, dict), "Expected a review packet or its five response fields.")
        if set(obj) == set(review_packet.RESPONSE_FIELDS):
            packet = dict(expected, response=obj)
        else:
            require(obj.get("packet_id") == expected["packet_id"], "Receipt is for a different submission.")
            packet = obj
        # The existing import checks the full context, reviewer, receipt, queue and frozen evidence.
        current = validate(directory, projects)
        require(current == path and _identity(current.lstat()) == _identity(held),
                "Review inbox replaced while reading.")
        require(_snapshot(os.stat(name, dir_fd=fd, follow_symlinks=False)) == before,
                "Review receipt replaced before import.")
        recorded = review_packet.record_response(db, packet)
        return dict(pending=False, decision=packet["response"]["decision"], added=recorded["added"])
    finally:
        os.close(fd)
