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
    """git's answer as text, read as bytes so no newline is translated (a path holding a carriage
    return arrives as it is named) and decoded with surrogateescape, so a path that is not valid
    UTF-8 survives the round trip instead of raising."""
    done = subprocess.run(["git", "-C", root] + args, capture_output=True, check=False, env=env)
    return subprocess.CompletedProcess(done.args, done.returncode, done.stdout.decode("utf-8", "surrogateescape"),
                                       done.stderr.decode("utf-8", "surrogateescape"))


def is_tree_id(value):
    """Whether `value` is a full git object id. A stored `baseline` or `tree` that is anything else
    never reaches git (it could read as an option) and is treated as an unreadable tree."""
    return isinstance(value, str) and _TREE_ID.match(value) is not None


def is_nfc(path):
    """Whether `path` is in Unicode normalization form C."""
    try:
        return unicodedata.is_normalized("NFC", path)
    except (TypeError, ValueError):
        return False


def shell_quote(path, escape_non_ascii=False):
    """`path` as one shell word on one line: single quotes for an ordinary name, bash `$'...'` with
    escapes when the name holds a quote, a backslash or a character that is not printable (a newline
    included), so a pasted line does what it says for that one file and nothing else. With
    `escape_non_ascii` every non-ASCII character is written as the `\\xNN` bytes of its UTF-8 form."""
    if not escape_non_ascii and all(c.isprintable() and c not in "'\\" for c in path):
        return "'%s'" % path
    out = []
    for c in path:
        if c == "'":
            out.append("\\'")
        elif c == "\\":
            out.append("\\\\")
        elif c.isprintable() and (c.isascii() or not escape_non_ascii):
            out.append(c)
        else:
            out.extend("\\x%02x" % b for b in c.encode("utf-8", "surrogateescape"))
    return "$'%s'" % "".join(out)


def display(path):
    """A changed path as the machine prints it in a sentence: bare when it is made of ordinary
    characters, quoted (`shell_quote`) otherwise -- one path stays one delimited token on one line. A
    name that is not in NFC prints in its `$'\\xNN'` escape form, so it never reads as a second copy of its
    NFC twin on the page."""
    if not is_nfc(path):
        return shell_quote(path, escape_non_ascii=True)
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


def strip_dot(path):
    """A project path without its leading `./`s; the spelling of every other character is kept, so a
    name that opens a file on disk still opens it."""
    while path.startswith("./"):
        path = path[2:]
    return path


def normalize(path):
    """One spelling of a declared path: no leading `./`, NFC. Declarations are stored in it; a name
    read from disk or from git is never put through it (see `listed_path`)."""
    return unicodedata.normalize("NFC", strip_dot(path))


def covers(entries, path):
    """Whether `path` matches an expected-file entry exactly, or lies under an entry ending in `/`.
    The comparison is by the names as they are (leading `./` aside): two names that differ only in
    Unicode normalization form are two files, and one that equals an entry only after normalization
    is not covered by it."""
    path = strip_dot(path)
    for entry in entries:
        entry = strip_dot(entry)
        if path == entry or (entry.endswith("/") and path.startswith(entry)):
            return True
    return False


def spelling_twin(entries, path):
    """The NFC spelling of `path` when it equals an expected entry only after normalization (an NFD
    name for an NFC declaration, a path under an entry ending in `/` whose name is NFD), else None.
    Such a path is not covered; `plan amend --file` cannot cover it, since declarations are stored in NFC."""
    if covers(entries, path):
        return None
    twin = normalize(path)
    return twin if covers([normalize(entry) for entry in entries], twin) else None


def listed_path(path):
    """A path git names, in the spelling the machine compares and prints: the name as it is on disk,
    without a leading `./`. NFC and NFD spellings of one name are two files and stay two entries.
    None when it is empty, absolute or holds a `..` segment -- git never names such a path, so one
    that arrives is a comparison the machine does not trust."""
    path = strip_dot(path)
    if not path or path.startswith("/") or ".." in path.split("/"):
        return None
    return path


def phase_entries(root, baseline, tree):
    """`(status, path)` for each path a phase changed, sorted by path, each name once, as it is on disk: those that differ between its baseline tree and `tree` and whose content in `tree` is
    not HEAD's (a file committed after the baseline is not the phase's work). The status is the
    path's against HEAD (`A`, `M`, `D`; a mode change reads `M`). None when git cannot read one of the
    trees, when it names no path for two trees that differ, or when it names a path the machine
    does not trust -- an unreadable baseline is told apart from a phase that changed nothing."""
    moved = diff_entries(root, baseline, tree)
    from_head = diff_entries(root, "HEAD", tree)
    if moved is None or from_head is None:
        return None
    if not moved and baseline != tree:
        return None
    status_of = {path: status[:1] for status, path in from_head}
    listed = {}
    for _, path in moved:
        if path not in status_of:
            continue
        spelling = listed_path(path)
        if spelling is None:
            return None
        listed[spelling] = status_of[path]
    return [(listed[path], path) for path in sorted(listed)]


def phase_changed(root, baseline, tree):
    """The paths of `phase_entries`; None when it is None."""
    entries = phase_entries(root, baseline, tree)
    return None if entries is None else [path for _, path in entries]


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
