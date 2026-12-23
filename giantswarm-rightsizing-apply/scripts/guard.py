#!/usr/bin/env python3
"""Allow exactly one right-sizing change to a values file, and nothing else.

Usage:
  guard.py --old OLD --new NEW --set PATH=VALUE --live QUANTITY

OLD is the file on the base branch, NEW the edited file. PATH is the path of
the one value the change sets, its keys joined with "/", for example
  data/values/keycloak/resources/requests/memory
and VALUE what it is set to. PATH ends in requests/memory or requests/cpu.
In a ConfigMap the key under `data` that holds the Helm values is read as
YAML, so the path goes on inside it. --live is the value the running
container has today, read from the cluster: memory with a unit (768Mi), CPU
in millicores (250m).

The change passes only when all of this holds:
  - Line by line, NEW differs from OLD in one place: the value line, up to
    three comment lines directly above it and, when the value is new, the
    bare parent keys it needs. The old value line may only change its value.
  - Both files parse, without duplicate keys, anchors, aliases or tags. A
    file with several documents holds Kubernetes manifests only.
  - Read as YAML, the files differ in one value only, the one at PATH, and
    it is VALUE.
  - In a ConfigMap, PATH leads into the values string under `data`.
  - Memory goes above both the file's and the running value, by at most 8
    times, and stays at or below a memory limit set next to it.
  - CPU goes below both, stays above 0, and the container is not
    Guaranteed QoS in the file.

Exit 0: passed. Exit 1: a rule is broken. Exit 2: a file could not be read
safely, or PyYAML is missing. Anything but 0 means: no commit, no pull request.

Needs PyYAML (the platform's `python` toolchain).
"""

import argparse
import math
import re
import sys
from fractions import Fraction

try:
    import yaml
except ImportError:  # fail closed, never fall back to a guess
    yaml = None

NUMBER = r"(?:0|[1-9][0-9]{0,14})(?:\.[0-9]{1,9})?"
SUFFIX = r"(?:Ki|Mi|Gi|Ti|k|M|G|T|m)"
QUANTITY = re.compile(rf"({NUMBER})({SUFFIX})?")
TARGET_LINE = re.compile(rf"( *)(memory|cpu):[ ]+([\"']?)({NUMBER}{SUFFIX}?)\3[ ]*(#.*)?")
PARENT_LINE = re.compile(r"( *)[A-Za-z0-9_][A-Za-z0-9_.-]*:[ ]*")
NAME = re.compile(r"[A-Za-z0-9${}_.-]{1,120}")
UNIT = {
    None: 1, "k": 10**3, "M": 10**6, "G": 10**9, "T": 10**12,
    "Ki": 2**10, "Mi": 2**20, "Gi": 2**30, "Ti": 2**40,
}
NULL = "tag:yaml.org,2002:null"
STR = "tag:yaml.org,2002:str"
MERGE = "tag:yaml.org,2002:merge"
MISSING = object()
MAX_COMMENT_LINES = 3
MAX_RAISE_FACTOR = 8


class Unreadable(Exception):
    pass


class Broken(Exception):
    pass


class Scalar:
    def __init__(self, tag, value):
        self.tag, self.value = tag, value

    def __eq__(self, other):
        return isinstance(other, Scalar) and (self.tag, self.value) == (other.tag, other.value)

    def __repr__(self):
        return "null" if self.tag == NULL else repr(self.value)


def read_text(path):
    try:
        with open(path, "rb") as handle:
            text = handle.read().decode("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise Unreadable(f"{path}: {error}")
    for ch in text:
        if ch != "\n" and (ord(ch) < 0x20 or ch in "\x7f\x85\u2028\u2029\ufeff"):
            raise Unreadable(f"{path}: control or line-break character U+{ord(ch):04X}")
    return text


def build(node, where):
    """PyYAML node graph -> dicts, lists and Scalars, refusing what is ambiguous."""
    if isinstance(node, yaml.ScalarNode):
        return Scalar(node.tag, node.value)
    if isinstance(node, yaml.SequenceNode):
        return [build(item, where) for item in node.value]
    out = {}
    for key, value in node.value:
        if key.tag == MERGE:
            raise Unreadable(f"{where}: merge key (<<) at line {key.start_mark.line + 1}")
        if not isinstance(key, yaml.ScalarNode):
            raise Unreadable(f"{where}: non-scalar key at line {key.start_mark.line + 1}")
        if key.tag != STR or (key.style is None
                              and re.match(r"[yYnN]$|[-+.]?[0-9]", key.value)):
            raise Unreadable(f"{where}: key {key.value!r} at line {key.start_mark.line + 1} "
                             "is not a plain string (Helm may read it as another key)")
        if key.value in out:
            raise Unreadable(f"{where}: key {key.value!r} is set twice "
                             f"(line {key.start_mark.line + 1})")
        out[key.value] = build(value, where)
    return out


def load(text, where):
    try:
        for token in yaml.scan(text, Loader=yaml.SafeLoader):
            if isinstance(token, (yaml.AliasToken, yaml.AnchorToken, yaml.TagToken,
                                  yaml.DirectiveToken)):
                raise Unreadable(f"{where}: anchor, alias, tag or directive at line "
                                 f"{token.start_mark.line + 1}")
        documents = [build(node, where) for node in yaml.compose_all(text, Loader=yaml.SafeLoader)
                     if node is not None
                     and not (isinstance(node, yaml.ScalarNode) and node.tag == NULL)]
    except yaml.YAMLError as error:
        raise Unreadable(f"{where}: not valid YAML: {' '.join(str(error).split())}")
    return documents


def expand_values(document, key, where):
    """Read the Helm values string under data/<key> of a ConfigMap as YAML."""
    data = document.get("data") if isinstance(document, dict) else None
    if not isinstance(data, dict) or key not in data:
        return False
    kind = document.get("kind")
    if not isinstance(kind, Scalar) or kind.value != "ConfigMap":
        return False
    value = data[key]
    if not isinstance(value, Scalar) or value.tag != STR:
        return False
    inner = load(value.value, f"{where} data/{key}")
    if len(inner) != 1 or not isinstance(inner[0], dict):
        raise Unreadable(f"{where}: data/{key} is not one YAML mapping")
    data[key] = inner[0]
    return True


def differences(old, new, path=()):
    if isinstance(old, dict) and isinstance(new, dict):
        for key in list(old) + [k for k in new if k not in old]:
            yield from differences(old.get(key, MISSING), new.get(key, MISSING), path + (key,))
    elif old != new or type(old) is not type(new):
        yield path, old, new


def get(tree, path):
    for key in path:
        if not isinstance(tree, dict) or key not in tree:
            return MISSING
        tree = tree[key]
    return tree


def quantity(node, what, kind):
    """Bytes or millicores of a Scalar; None for null or missing."""
    if node is MISSING or (isinstance(node, Scalar) and node.tag == NULL):
        return None
    if not isinstance(node, Scalar):
        raise Unreadable(f"{what}: not a single value")
    return parse(node.value, what, kind)


def parse(text, what, kind):
    """Whole bytes or whole millicores, rounded up as Kubernetes does."""
    match = QUANTITY.fullmatch(text)
    if not match:
        raise Unreadable(f"{what}: cannot read quantity {text!r}")
    number, unit = Fraction(match.group(1)), match.group(2)
    if kind == "memory":
        if unit == "m":
            raise Unreadable(f"{what}: {text!r} is not a memory quantity")
        return math.ceil(number * UNIT[unit])
    if unit not in (None, "m"):
        raise Unreadable(f"{what}: {text!r} is not a CPU quantity")
    return math.ceil(number * (1 if unit == "m" else 1000))


def check_lines(old_text, new_text, kind):
    """The line-level rule: nothing but the one value line may change."""
    a, b = old_text.split("\n"), new_text.split("\n")
    head = 0
    while head < min(len(a), len(b)) and a[head] == b[head]:
        head += 1
    tail = 0
    while tail < min(len(a), len(b)) - head and a[-1 - tail] == b[-1 - tail]:
        tail += 1
    removed, added = a[head:len(a) - tail], b[head:len(b) - tail]
    if not added:
        raise Broken("the new file adds no value line")
    target = TARGET_LINE.fullmatch(added[-1])
    if not target or target.group(2) != kind:
        raise Broken(f"the last changed line is not a `{kind}: VALUE` line: {added[-1].strip()!r}")
    comments, parents = 0, 0
    for line in added[:-1]:
        if line.strip().startswith("#"):
            if "$" in line:
                raise Broken("a comment with `$` could be read as a Flux substitution")
            comments += 1
        elif comments == 0 and PARENT_LINE.fullmatch(line):
            parents += 1
        else:
            raise Broken("a changed line is neither the value, a comment above it "
                         f"nor a parent key before those: {line.strip()!r}")
    if comments > MAX_COMMENT_LINES:
        raise Broken(f"more than {MAX_COMMENT_LINES} comment lines added")
    if len(removed) > 1:
        raise Broken(f"{len(removed)} lines of the old file changed; only the value line may")
    if removed:
        before = TARGET_LINE.fullmatch(removed[0])
        if (not before or parents or before.group(1, 2) != target.group(1, 2)
                or (before.group(5) or "").strip() != (target.group(5) or "").strip()):
            raise Broken("the old line may only change its value: "
                         f"{removed[0].strip()!r} -> {added[-1].strip()!r}")
    elif target.group(5):
        raise Broken("a new value line carries no trailing comment")


def check(old_text, new_text, target, value, live):
    path = tuple(target.split("/"))
    if len(path) < 2 or path[-2] != "requests" or path[-1] not in ("memory", "cpu") or "" in path or "limits" in path:
        raise Broken(f"{target}: only a path ending in requests/memory or requests/cpu may be set")
    kind = path[-1]
    check_lines(old_text, new_text, kind)
    old_docs, new_docs = load(old_text, "old"), load(new_text, "new")
    if len(old_docs) != len(new_docs):
        raise Broken("the number of YAML documents changed")
    if len(new_docs) > 1 and not all(isinstance(d, dict) and isinstance(d.get("kind"), Scalar)
                                     and d["kind"].tag == STR for d in old_docs + new_docs):
        raise Unreadable("several documents that are not Kubernetes manifests; "
                         "Helm versions read such a values file differently")
    expanded = []
    for old_doc, new_doc in zip(old_docs, new_docs):
        both = False
        if path[0] == "data" and len(path) >= 4:
            both = expand_values(new_doc, path[1], "new")
            if both != expand_values(old_doc, path[1], "old"):
                raise Broken(f"data/{path[1]} holds values in one file only")
        expanded.append(both)

    found, changed_doc = [], None
    for number, (old_doc, new_doc) in enumerate(zip(old_docs, new_docs)):
        for item in differences(old_doc, new_doc):
            found.append(item)
            changed_doc = number
    if not found:
        raise Broken("the new file changes no value")
    if len(found) > 1:
        listed = ", ".join("/".join(p) for p, _, _ in found[:5])
        raise Broken(f"{len(found)} values differ ({listed}); only {target} may")
    where, before, after = found[0]
    old_doc, new_doc = old_docs[changed_doc], new_docs[changed_doc]
    kind_of = new_doc.get("kind") if isinstance(new_doc, dict) else None
    if isinstance(kind_of, Scalar) and not expanded[changed_doc]:
        raise Broken(f"the document is a {kind_of.value}: the path has to lead into the "
                     "values string, data/<valuesKey>/..., present in both files")
    if path[: len(where)] != where:
        raise Broken(f"the file changes {'/'.join(where)}, not {target}")

    # The difference may sit above PATH when parent keys were added: then the
    # added part has to be the bare chain of keys down to PATH.
    if where != path:
        if before is not MISSING:
            raise Broken(f"{'/'.join(where)} is set to something else in the old file; "
                         "the path does not lead to a value there")
        node = after
        for key in path[len(where):]:
            if not isinstance(node, dict) or list(node) != [key]:
                raise Broken(f"under {'/'.join(where)} more than the one key "
                             f"down to {target} was added")
            node = node[key]
        before, after = MISSING, node
    if not isinstance(after, Scalar) or after.value != value:
        shown = "nothing" if after is MISSING else repr(after)
        raise Broken(f"the file sets {shown} at {target}, not {value}")
    if before is not MISSING and (not isinstance(before, Scalar) or before.tag == NULL):
        raise Broken(f"{target} was null or not a single value before; that is the "
                     "owner's decision")

    new_amount = parse(value, target, kind)
    if kind == "memory" and not re.search(r"[A-Za-z]$", value):
        raise Broken(f"memory value {value} has no unit")
    if live is None or not re.fullmatch(
            rf"{NUMBER}(?:Ki|Mi|Gi|Ti|k|M|G|T)" if kind == "memory" else rf"{NUMBER}m", live):
        raise Broken("--live is required: the running value, memory with a unit (768Mi), "
                     "CPU in millicores (250m)")
    live_amount = parse(live, "--live", kind)
    file_amount = quantity(before, "old value", kind)
    shown = f"{live} running" if file_amount is None else f"{before.value} (running {live})"

    resources = path[:-2]
    if kind == "memory":
        base = live_amount if file_amount is None else max(live_amount, file_amount)
        if new_amount <= base:
            raise Broken(f"memory must go up: {shown} -> {value}")
        if live_amount < 2**20 or new_amount > MAX_RAISE_FACTOR * base:
            raise Broken(f"{shown} -> {value}: a running value below 1Mi or a raise beyond "
                         f"{MAX_RAISE_FACTOR} times looks like a unit slip")
        limit = quantity(get(new_doc, resources + ("limits", "memory")), "memory limit", "memory")
        if limit is not None and new_amount > limit:
            raise Broken(f"request {value} is above the memory limit set next to it")
    else:
        if not 0 < new_amount < (live_amount if file_amount is None else min(live_amount, file_amount)):
            raise Broken(f"CPU must go down and stay above 0: {shown} -> {value}")
        cpu_limit = quantity(get(old_doc, resources + ("limits", "cpu")), "CPU limit", "cpu")
        mem_limit = quantity(get(old_doc, resources + ("limits", "memory")), "memory limit", "memory")
        mem_request = quantity(get(old_doc, resources + ("requests", "memory")),
                               "memory request", "memory")
        cpu_request = file_amount
        if (cpu_limit is not None and mem_limit is not None
                and cpu_request in (None, cpu_limit) and mem_request in (None, mem_limit)):
            raise Broken("the container is Guaranteed QoS in this file "
                         "(requests equal limits, or default to them)")

    name = get(new_doc, ("metadata", "name"))
    label = f"{name.value}: " if isinstance(name, Scalar) and NAME.fullmatch(name.value) else ""
    return f"{label}{target}: {shown} -> {value}"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--old", required=True)
    parser.add_argument("--new", required=True)
    parser.add_argument("--set", required=True, dest="target", metavar="PATH=VALUE")
    parser.add_argument("--live", metavar="QUANTITY")  # required; checked below
    args = parser.parse_args(argv)
    path, _, value = args.target.rpartition("=")
    try:
        if yaml is None:
            raise Unreadable("PyYAML is not installed; start the session with the "
                             "python toolchain")
        if not path or not value:
            raise Unreadable("--set expects PATH=VALUE")
        result = check(read_text(args.old), read_text(args.new), path, value, args.live)
    except Unreadable as error:
        print(f"UNREADABLE {error}")
        return 2
    except Broken as error:
        print(f"FAIL  {error}")
        print("GUARD FAILED")
        return 1
    except Exception as error:  # anything unforeseen fails closed
        print(f"UNREADABLE {type(error).__name__}: {' '.join(str(error).split())[:200]}")
        return 2
    print(f"ok    {result}")
    print("GUARD PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
