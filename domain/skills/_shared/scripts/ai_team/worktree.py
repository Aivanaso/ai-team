"""The working tree as one hash. `fingerprint` writes the whole tree -- tracked changes and
untracked files alike, minus what the project ignores -- into a throwaway index and returns
its git tree id, so two moments of the tree compare as two strings and, when they differ,
`changed_between` names the paths. Nothing touches the project's own index."""

import os
import re
import subprocess
import tempfile
import unicodedata


_TREE_ID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
_BARE_PATH = re.compile(r"[A-Za-z0-9_./+@%:,=-]+\Z")


def _git(root, args, env=None):
    # surrogateescape: a path that is not valid UTF-8 survives the round trip instead of raising
    return subprocess.run(["git", "-C", root] + args, capture_output=True, text=True, errors="surrogateescape",
                          check=False, env=env)


def is_tree_id(value):
    """Whether `value` is a full git object id. A stored `baseline` or `tree` that is anything else
    never reaches git (it could read as an option) and is treated as an unreadable tree."""
    return isinstance(value, str) and _TREE_ID.match(value) is not None


def shell_quote(path):
    """`path` as one shell word on one line: single quotes for an ordinary name, bash `$'...'` with
    escapes when the name holds a quote, a backslash or a character that is not printable (a newline
    included), so a pasted line does what it says for that one file and nothing else."""
    if all(c.isprintable() and c not in "'\\" for c in path):
        return "'%s'" % path
    out = []
    for c in path:
        if c == "'":
            out.append("\\'")
        elif c == "\\":
            out.append("\\\\")
        elif c.isprintable():
            out.append(c)
        else:
            out.extend("\\x%02x" % b for b in c.encode("utf-8", "surrogateescape"))
    return "$'%s'" % "".join(out)


def display(path):
    """A changed path as the machine prints it in a sentence: bare when it is made of ordinary
    characters, quoted (`shell_quote`) otherwise -- one path stays one delimited token on one line."""
    return path if _BARE_PATH.match(path) else shell_quote(path)


def describe(lines):
    """`STATUS<TAB>path` lines as one sentence fragment: `M src/app.py; A 'a b.py'`."""
    return "; ".join("%s %s" % (line.partition("\t")[0], display(line.partition("\t")[2])) for line in lines)


def diff_entries(root, old_tree, new_tree):
    """`(status, path)` pairs between two tree ids, paths read NUL-separated so a non-ASCII or
    odd name arrives byte for byte (git quotes it otherwise); None when git cannot compare them."""
    if not all(value == "HEAD" or is_tree_id(value) for value in (old_tree, new_tree)):
        return None
    diff = _git(root, ["diff-tree", "-r", "-z", "--no-renames", "--name-status", old_tree, new_tree])
    if diff.returncode != 0:
        return None
    fields = diff.stdout.split("\0")
    if fields and fields[-1] == "":
        fields.pop()
    if len(fields) % 2:
        return None
    return list(zip(fields[0::2], fields[1::2]))


def fingerprint(root):
    """The tree id of the working tree, or None when the repository cannot say (no commit yet,
    not a git repository)."""
    handle, index = tempfile.mkstemp(prefix="ai-team-index-")
    os.close(handle)
    os.unlink(index)  # git creates the index itself; an empty existing file is a corrupt one
    env = dict(os.environ, GIT_INDEX_FILE=index)
    try:
        if _git(root, ["read-tree", "HEAD"], env).returncode != 0:
            return None
        if _git(root, ["add", "-A"], env).returncode != 0:
            return None
        # .ai-team/ is the machine's own ledger, written between two settles: never part of the tree
        # (dropped from the throwaway index afterwards -- naming an ignored path in a pathspec makes git exit 1)
        if _git(root, ["rm", "-r", "-q", "--cached", "--ignore-unmatch", "--", ".ai-team"], env).returncode != 0:
            return None
        written = _git(root, ["write-tree"], env)
        return written.stdout.strip() or None if written.returncode == 0 else None
    finally:
        if os.path.exists(index):
            os.unlink(index)


def changed_between(root, old_tree, new_tree):
    """`STATUS<TAB>path` lines between two tree ids; empty when git cannot compare them."""
    return ["%s\t%s" % entry for entry in diff_entries(root, old_tree, new_tree) or []]


def normalize(path):
    """One spelling of a project path: no leading `./`, NFC."""
    while path.startswith("./"):
        path = path[2:]
    return unicodedata.normalize("NFC", path)


def covers(entries, path):
    """Whether `path` matches an expected-file entry exactly, or lies under an entry ending in `/`."""
    path = normalize(path)
    for entry in entries:
        entry = normalize(entry)
        if path == entry or (entry.endswith("/") and path.startswith(entry)):
            return True
    return False


def phase_changed(root, baseline, tree):
    """The paths a phase changed: those that differ between its baseline tree and `tree` and
    whose content in `tree` is not HEAD's (a file committed after the baseline is not the phase's
    work). Sorted; None when git cannot read one of the trees, so an unreadable baseline is told
    apart from a phase that changed nothing."""
    moved = diff_entries(root, baseline, tree)
    from_head = diff_entries(root, "HEAD", tree)
    if moved is None or from_head is None:
        return None
    ahead_of_head = {path for _, path in from_head}
    return sorted({path for _, path in moved if path in ahead_of_head})


def restore_commands(old_tree, changed):
    """One shell line per changed path that puts the working tree back to `old_tree` -- the
    blobs are in the object database because `fingerprint` wrote them. A path that became a
    symlink is removed before the blob is written, so the write never goes through the link."""
    if not is_tree_id(old_tree):
        return []
    commands = []
    for line in changed:
        status, _, path = line.partition("\t")
        quoted = shell_quote(path)
        if status.startswith("A"):
            commands.append("rm -- %s" % quoted)
        else:
            commands.append("rm -f -- %s && git cat-file blob %s:%s > %s" % (quoted, old_tree, quoted, quoted))
    return commands
