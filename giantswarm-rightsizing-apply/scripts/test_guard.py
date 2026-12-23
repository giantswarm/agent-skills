#!/usr/bin/env python3
"""Tests for guard.py: python3 -m unittest discover -s giantswarm-rightsizing-apply/scripts"""

import contextlib
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import guard  # noqa: E402

BASE = """\
apiVersion: v1
data:
  values: |
    image:
      tag: "3.8.0"
    extraArgs:
      - --verbose
      - --port=8080
    resources:
      requests:
        cpu: 100m
        memory: 1024M
      limits:
        cpu: 1000m
        memory: 3072M
    sub:
      enabled: true
      realm:
        name: x
kind: ConfigMap
metadata:
  name: demo-user-values
"""
MEM = "data/values/resources/requests/memory"
CPU = "data/values/resources/requests/cpu"
SUB = "data/values/sub/resources/requests/memory"
SUB_BLOCK = ("      resources:\n        requests:\n"
             "          # peak 789Mi over 14d, 2026-12-22\n          memory: 800Mi\n")
WITH_SUB = BASE.replace("      realm:", SUB_BLOCK + "      realm:")
PLAIN = "resources:\n  requests:\n    cpu: 100m\n    memory: 1Gi\n  limits:\n    cpu: 100m\n    memory: 1Gi\n"


NO_LIVE = object()


def run(old, new, target, live=None):
    if live is None:  # a running value that never decides: the file's value does
        live = "1Mi" if target.split("=")[0].endswith("memory") else "100000m"
    with tempfile.TemporaryDirectory() as tmp:
        paths = []
        for name, text in (("old", old), ("new", new)):
            path = os.path.join(tmp, name)
            with open(path, "wb") as handle:
                handle.write(text if isinstance(text, bytes) else text.encode())
            paths.append(path)
        argv = ["--old", paths[0], "--new", paths[1], "--set", target]
        if live is not NO_LIVE:
            argv += ["--live", live]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = guard.main(argv)
        return code, out.getvalue()


class GuardTest(unittest.TestCase):
    def passes(self, text, *args, **kwargs):
        code, out = run(*args, **kwargs)
        self.assertEqual(code, 0, out)
        self.assertIn(text, out)

    def fails(self, text, *args, code=1, **kwargs):
        got, out = run(*args, **kwargs)
        self.assertEqual(got, code, out)
        self.assertIn(text, out)

    def tree_fails(self, text, *args, code=1, **kwargs):
        """Refused by the whole guard, and by the YAML rule alone with this message."""
        got, out = run(*args, **kwargs)
        self.assertNotEqual(got, 0, out)
        saved, guard.check_lines = guard.check_lines, lambda *a: None
        try:
            self.fails(text, *args, code=code, **kwargs)
        finally:
            guard.check_lines = saved

    # memory, value already in the file
    def test_memory_raise(self):
        self.passes("demo-user-values: " + MEM + ": 1024M (running 1Mi) -> 1400Mi",
                    BASE, BASE.replace("1024M", "1400Mi"), f"{MEM}=1400Mi")

    def test_memory_raise_with_comments(self):
        new = BASE.replace("        memory: 1024M",
                           "        # peak 1387Mi\n        memory: 1400Mi")
        self.passes("GUARD PASSED", BASE, new, f"{MEM}=1400Mi")

    def test_memory_lowered(self):
        self.fails("memory must go up", BASE, BASE.replace("1024M", "900Mi"), f"{MEM}=900Mi")

    def test_memory_same_number_smaller_unit(self):
        self.fails("memory must go up", BASE.replace("1024M", "1024Mi"), BASE, f"{MEM}=1024M")

    def test_memory_same_bytes_other_spelling(self):
        old = BASE.replace("1024M", "1024Mi")
        self.fails("memory must go up", old, old.replace("1024Mi", "1Gi"), f"{MEM}=1Gi")

    def test_memory_unchanged(self):
        self.tree_fails("changes no value", BASE, BASE, f"{MEM}=1024M")

    def test_memory_equal_to_limit_passes(self):
        self.passes("GUARD PASSED", BASE, BASE.replace("1024M", "3072M"), f"{MEM}=3072M")

    def test_memory_above_limit(self):
        self.fails("above the memory limit", BASE, BASE.replace("1024M", "4Gi"), f"{MEM}=4Gi")

    def test_memory_above_flow_style_limit(self):
        old = "resources:\n  requests:\n    memory: 1Gi\n  limits: {memory: 2Gi}\n"
        self.fails("above the memory limit", old, old.replace("1Gi", "8Gi"),
                   "resources/requests/memory=8Gi")

    def test_memory_removed(self):
        new = BASE.replace("        memory: 1024M\n", "")
        self.tree_fails("the file sets nothing", BASE, new, f"{MEM}=1400Mi")

    def test_memory_emptied(self):
        self.tree_fails("the file sets null", BASE, BASE.replace("memory: 1024M", "memory:"), f"{MEM}=1400Mi")

    def test_milli_memory(self):
        self.fails("not a memory quantity", BASE, BASE.replace("1024M", "2000m"), f"{MEM}=2000m", code=2)

    def test_scientific(self):
        self.tree_fails("cannot read quantity", BASE, BASE.replace("1024M", "2e9"), f"{MEM}=2e9", code=2)

    def test_leading_zero(self):
        self.tree_fails("cannot read quantity", BASE, BASE.replace("1024M", "01000000000"),
                   f"{MEM}=01000000000", code=2)

    def test_unitless_new_memory(self):
        self.fails("has no unit", BASE, BASE.replace("1024M", "2000000000"), f"{MEM}=2000000000")

    def test_quoted_quantities(self):
        old = BASE.replace("1024M", '"1024M"').replace("3072M", '"3072M"')
        self.passes("GUARD PASSED", old, old.replace('"1024M"', '"1400Mi"'), f"{MEM}=1400Mi")

    def test_trailing_comment_on_limit(self):
        old = BASE.replace("3072M", "3072M # headroom")
        self.passes("GUARD PASSED", old, old.replace("1024M", "1400Mi"), f"{MEM}=1400Mi")

    def test_running_value_above_the_file(self):
        new = BASE.replace("1024M", "1400Mi")
        self.fails("memory must go up", BASE, new, f"{MEM}=1400Mi", live="2Gi")
        self.passes("1024M (running 1300Mi) -> 1400Mi", BASE, new, f"{MEM}=1400Mi", live="1300Mi")

    def test_live_is_required(self):
        self.fails("--live is required", BASE, BASE.replace("1024M", "1400Mi"),
                   f"{MEM}=1400Mi", live=NO_LIVE)

    def test_null_is_the_owners_decision(self):
        old = BASE.replace("memory: 1024M", "memory: null")
        self.tree_fails("was null or not a single value", old, BASE, f"{MEM}=1024M")

    # the change must be the one value
    def test_limit_is_never_set(self):
        self.fails("only a path ending in", BASE, BASE.replace("3072M", "4Gi"),
                   "data/values/resources/limits/memory=4Gi")

    def test_set_must_match_the_change(self):
        self.fails("the file changes data/values/resources/limits/memory",
                   BASE, BASE.replace("3072M", "4Gi"), f"{MEM}=4Gi")

    def test_set_value_must_match(self):
        self.fails("not 1400Mi", BASE, BASE.replace("1024M", "2000Mi"), f"{MEM}=1400Mi")

    def test_second_change_elsewhere(self):
        new = BASE.replace("1024M", "1400Mi").replace("3.8.0", "3.9.0")
        self.tree_fails("2 values differ", BASE, new, f"{MEM}=1400Mi")

    def test_requoting_another_value(self):
        new = BASE.replace("1024M", "1400Mi").replace('"3.8.0"', "3.8")
        self.tree_fails("2 values differ", BASE, new, f"{MEM}=1400Mi")

    def test_raise_plus_lowered_limit(self):
        new = BASE.replace("1024M", "1400Mi").replace("3072M", "2Gi")
        self.tree_fails("2 values differ", BASE, new, f"{MEM}=1400Mi")

    def test_list_change(self):
        new = BASE.replace("1024M", "1400Mi").replace("--verbose", "--quiet")
        self.tree_fails("2 values differ", BASE, new, f"{MEM}=1400Mi")

    def test_change_outside_the_values_string(self):
        new = BASE.replace("1024M", "1400Mi").replace("demo-user-values", "other")
        self.fails("the last changed line", BASE, new, f"{MEM}=1400Mi")
        short = "data:\n  other: a\n  values: |\n    resources:\n      requests:\n        memory: 1Gi\nkind: ConfigMap\n"
        new = short.replace("1Gi", "2Gi").replace("other: a", "other: b")
        self.tree_fails("2 values differ", short, new, f"{MEM}=2Gi")

    def test_key_named_like_memory(self):
        old = BASE.replace("    sub:", "    memcached:\n      allocatedMemory: 1024\n    sub:")
        self.fails("only a path ending in", old, old.replace("1024\n", "8192\n"),
                   "data/values/memcached/allocatedMemory=8192")

    def test_too_many_lines(self):
        new = BASE.replace("        memory: 1024M", "        # c\n" * 9 + "        memory: 1400Mi")
        self.fails("comment lines added", BASE, new, f"{MEM}=1400Mi")

    def test_line_break_character_in_comment(self):
        hidden = ("        # peak\u2028      limits:\u2028        memory: 2Gi\u2028      requests:\n"
                  "        memory: 1400Mi")
        self.fails("U+2028", BASE, BASE.replace("        memory: 1024M", hidden), f"{MEM}=1400Mi", code=2)

    def test_escape_character(self):
        new = BASE.replace("        memory: 1024M", "        # \x1b[0m\n        memory: 1400Mi")
        self.fails("U+001B", BASE, new, f"{MEM}=1400Mi", code=2)

    def test_crlf(self):
        new = BASE.replace("1024M", "1400Mi").replace("\n", "\r\n")
        self.fails("U+000D", BASE, new, f"{MEM}=1400Mi", code=2)

    def test_not_utf8(self):
        self.fails("UNREADABLE", b"\xff\xfe", b"\xff", f"{MEM}=1400Mi", code=2)

    def test_invalid_yaml(self):
        old = "tolerations:\n- key: a\n"
        new = "tolerations:\nresources:\n  requests:\n    memory: 800Mi\n- key: a\n"
        self.fails("not valid YAML", old, new, "resources/requests/memory=800Mi", live="700Mi", code=2)

    # the third review's cases
    def test_tag_on_another_key(self):
        old = "resources:\n  requests:\n    memory: 1Gi\nmain:\n  requests:\n    memory: 2Gi\n"
        new = old.replace("memory: 1Gi", "memory: 2Gi").replace("  requests:\n    memory: 2Gi\n", "  !!binary requests:\n    memory: 2Gi\n")
        code, out = run(old, new, "resources/requests/memory=2Gi")
        self.assertNotEqual(code, 0, out)

    def test_existing_tag_is_refused(self):
        old = "resources:\n  requests:\n    memory: 1Gi\nother: !!str 5\n"
        self.fails("anchor, alias, tag", old, old.replace("1Gi", "2Gi"),
                   "resources/requests/memory=2Gi", code=2)

    def test_tag_on_the_value(self):
        old = "resources:\n  requests:\n    memory: 1Gi\n"
        self.fails("the last changed line", old, old.replace("1Gi", "!!int 2Gi"),
                   "resources/requests/memory=2Gi")

    def test_requoting_next_line(self):
        old = 'resources:\n  requests:\n    memory: 1Gi\nA: "y"\n'
        new = old.replace("1Gi", "2Gi").replace('"y"', "y")
        self.fails("the last changed line", old, new, "resources/requests/memory=2Gi")

    def test_deleting_a_comment(self):
        old = "resources:\n  requests:\n    # owner: keep at 1Gi\n    memory: 1Gi\n"
        new = "resources:\n  requests:\n    memory: 2Gi\n"
        self.fails("lines of the old file changed", old, new, "resources/requests/memory=2Gi")

    def test_trailing_comment_is_kept(self):
        old = "resources:\n  requests:\n    memory: 1Gi # was 512Mi\n"
        self.passes("GUARD PASSED", old, old.replace("1Gi", "2Gi"), "resources/requests/memory=2Gi")
        self.fails("may only change its value", old, old.replace("1Gi # was 512Mi", "2Gi"),
                   "resources/requests/memory=2Gi")

    def test_guaranteed_with_decimal_cpu(self):
        old = "resources:\n  requests:\n    cpu: 2.01\n    memory: 4.1G\n  limits:\n    cpu: 2010m\n    memory: 4100M\n"
        self.fails("Guaranteed", old, old.replace("cpu: 2.01", "cpu: 10m"), "resources/requests/cpu=10m")

    def test_cpu_passes_when_only_memory_is_equal(self):
        old = "resources:\n  requests:\n    cpu: 100m\n    memory: 1Gi\n  limits:\n    cpu: 1\n    memory: 1Gi\n"
        self.passes("GUARD PASSED", old, old.replace("cpu: 100m", "cpu: 10m"), "resources/requests/cpu=10m")

    def test_same_bytes_is_no_raise(self):
        old = "resources:\n  requests:\n    memory: 4.1G\n"
        self.fails("memory must go up", old, old.replace("4.1G", "4100M"), "resources/requests/memory=4100M")

    def test_cpu_same_amount(self):
        self.fails("CPU must go down", BASE, BASE.replace("cpu: 100m", "cpu: 0.1"), f"{CPU}=0.1")

    def test_plain_values_with_two_documents(self):
        old = "resources:\n  limits:\n    cpu: 100m\n    memory: 1Gi\n---\nresources:\n  requests:\n    cpu: 100m\n    memory: 1Gi\n"
        self.fails("several documents", old, old.replace("    cpu: 100m\n    memory: 1Gi\n", "    cpu: 10m\n    memory: 1Gi\n", 2).replace("cpu: 10m", "cpu: 100m", 1),
                   "resources/requests/cpu=10m", code=2)

    def test_alias(self):
        old = "a: &a 1\nb: *a\nresources:\n  requests:\n    memory: 1Gi\n"
        self.fails("anchor, alias, tag", old, old.replace("1Gi", "2Gi"),
                   "resources/requests/memory=2Gi", code=2)

    def test_next_line_character(self):
        new = BASE.replace("        memory: 1024M", "        # a\u0085b\n        memory: 1400Mi")
        self.fails("U+0085", BASE, new, f"{MEM}=1400Mi", code=2)

    def test_values_string_with_two_documents(self):
        old = BASE.replace("    sub:", "    ---\n    sub:")
        self.fails("not one YAML mapping", old, old.replace("1024M", "1400Mi"), f"{MEM}=1400Mi", code=2)

    def test_values_in_one_file_only(self):
        old = BASE.replace("  values: |", "  values:")
        code, out = run(old, BASE.replace("1024M", "1400Mi"), f"{MEM}=1400Mi")
        self.assertNotEqual(code, 0, out)

    def test_without_pyyaml(self):
        saved, guard.yaml = guard.yaml, None
        try:
            self.fails("PyYAML is not installed", BASE, BASE.replace("1024M", "1400Mi"),
                       f"{MEM}=1400Mi", code=2)
        finally:
            guard.yaml = saved

    def test_root_level_requests(self):
        old = "data:\n  values: |\n    requests:\n      memory: 1Gi\nkind: ConfigMap\n"
        self.passes("GUARD PASSED", old, old.replace("1Gi", "2Gi"), "data/values/requests/memory=2Gi")

    # the fourth review's cases
    def test_path_outside_the_values_string(self):
        block = "resources:\n  requests:\n    memory: 800Mi\n"
        new = BASE.replace("kind: ConfigMap", block + "kind: ConfigMap")
        self.fails("has to lead into the values string", BASE, new,
                   "resources/requests/memory=800Mi", live="700Mi")
        new = BASE.replace("kind: ConfigMap", "  requests:\n    memory: 800Mi\nkind: ConfigMap")
        self.fails("has to lead into the values string", BASE, new,
                   "data/requests/memory=800Mi", live="700Mi")

    def test_key_helm_reads_differently(self):
        old = '"true":\n  resources:\n    requests:\n      memory: 4Gi\n'
        new = old + "on:\n  resources:\n    requests:\n      memory: 800Mi\n"
        self.fails("not a plain string", old, new, "on/resources/requests/memory=800Mi",
                   live="700Mi", code=2)

    def test_merge_key_without_alias(self):
        old = "app:\n  <<: {a: 1}\n  resources:\n    requests:\n      memory: 1Gi\n"
        self.fails("merge key", old, old.replace("1Gi", "2Gi"),
                   "app/resources/requests/memory=2Gi", code=2)

    def test_cpu_running_below_the_file(self):
        self.fails("CPU must go down", BASE, BASE.replace("cpu: 100m", "cpu: 80m"),
                   f"{CPU}=80m", live="50m")

    def test_kind_of_line_and_path_differ(self):
        self.fails("the last changed line is not a `cpu: VALUE` line",
                   BASE, BASE.replace("1024M", "1400Mi"), f"{CPU}=1400Mi")

    def test_parent_after_comment(self):
        new = BASE.replace("      realm:", "      # note\n      resources:\n        requests:\n          memory: 800Mi\n      realm:")
        self.fails("neither the value", BASE, new, f"{SUB}=800Mi", live="768Mi")

    def test_comment_with_dollar(self):
        new = BASE.replace("        memory: 1024M", "        # ${x}\n        memory: 1400Mi")
        self.fails("Flux substitution", BASE, new, f"{MEM}=1400Mi")

    def test_unit_slip(self):
        old = "resources:\n  requests:\n    memory: 1Gi\n"
        self.fails("unit slip", old, old.replace("1Gi", "1400Gi"), "resources/requests/memory=1400Gi")
        self.fails("unit slip", old, old.replace("1Gi", "2Gi"), "resources/requests/memory=2Gi", live="0Mi")

    def test_rounding_up(self):
        old = "resources:\n  requests:\n    cpu: 100.5m\n    memory: 1Gi\n  limits:\n    cpu: 101m\n    memory: 1Gi\n"
        self.fails("Guaranteed", old, old.replace("100.5m", "10m"), "resources/requests/cpu=10m")

    def test_trailing_document_marker(self):
        old = "kind: X\nresources:\n  requests:\n    memory: 1Gi\n---\n"
        code, out = run(old, old.replace("1Gi", "2Gi"), "resources/requests/memory=2Gi")
        self.assertIn("the document is a X", out)
        old = "resources:\n  requests:\n    memory: 1Gi\n---\n"
        self.passes("GUARD PASSED", old, old.replace("1Gi", "2Gi"), "resources/requests/memory=2Gi")

    def test_root_level_requests_in_plain_values(self):
        old = "requests:\n  memory: 1Gi\n"
        self.passes("GUARD PASSED", old, old.replace("1Gi", "2Gi"), "requests/memory=2Gi")

    def test_unexpected_error_fails_closed(self):
        saved, guard.check_lines = guard.check_lines, lambda *a: 1 / 0
        try:
            self.fails("ZeroDivisionError", BASE, BASE.replace("1024M", "1400Mi"),
                       f"{MEM}=1400Mi", code=2)
        finally:
            guard.check_lines = saved

    # the fifth review's cases
    def test_key_go_reads_as_bool_or_number(self):
        for key in ("y", "N", "1e3", "0X1F", "08"):
            old = f'"true":\n  a: 1\n{key}:\n  resources:\n    requests:\n      memory: 1Gi\n'
            self.fails("not a plain string", old, old.replace("1Gi", "2Gi"),
                       f"{key}/resources/requests/memory=2Gi", code=2)

    def test_documents_with_a_kind_that_is_no_name(self):
        old = "kind: {}\nresources:\n  requests:\n    memory: 4Gi\n---\nkind: {}\nx: 1\n"
        new = old + "resources:\n  requests:\n    memory: 800Mi\n"
        self.fails("several documents", old, new, "resources/requests/memory=800Mi",
                   live="700Mi", code=2)

    def test_cpu_zero_in_the_file(self):
        old = "resources:\n  requests:\n    cpu: 0\n"
        self.fails("CPU must go down", old, old.replace("cpu: 0", "cpu: 50m"),
                   "resources/requests/cpu=50m", live="100m")

    def test_limits_in_the_path(self):
        old = "resources:\n  limits:\n    memory: 1Gi\n"
        new = old + "    requests:\n      memory: 800Mi\n"
        self.fails("only a path ending", old, new, "resources/limits/requests/memory=800Mi",
                   live="700Mi")

    def test_cpu_in_a_memory_unit(self):
        old = "resources:\n  requests:\n    cpu: 2\n"
        self.tree_fails("not a CPU quantity", old, old.replace("cpu: 2", "cpu: 0.001Ki"),
                        "resources/requests/cpu=0.001Ki", code=2)

    def test_raise_bound(self):
        old = "resources:\n  requests:\n    memory: 1Gi\n"
        self.passes("GUARD PASSED", old, old.replace("1Gi", "8Gi"), "resources/requests/memory=8Gi")
        self.fails("unit slip", old, old.replace("1Gi", "8193Mi"), "resources/requests/memory=8193Mi")

    def test_cpu_without_limits(self):
        old = "resources:\n  requests:\n    cpu: 100m\n"
        self.passes("GUARD PASSED", old, old.replace("100m", "10m"), "resources/requests/cpu=10m")

    # duplicate and merged keys
    def test_duplicate_parent(self):
        old = BASE.replace("    sub:", "    resources:\n    sub:")
        self.fails("set twice", old, old.replace("1024M", "1400Mi"), f"{MEM}=1400Mi", code=2)

    def test_duplicate_through_quoted_key(self):
        old = 'resources:\n  requests:\n    "memory": 4Gi\n'
        new = old + "    memory: 800Mi\n"
        self.fails("set twice", old, new, "resources/requests/memory=800Mi", live="700Mi", code=2)

    def test_duplicate_through_spaced_key(self):
        old = "resources :\n  requests:\n    memory: 4Gi\n  limits:\n    memory: 8Gi\n"
        new = old + "resources:\n  requests:\n    memory: 800Mi\n"
        self.fails("set twice", old, new, "resources/requests/memory=800Mi", live="700Mi", code=2)

    def test_merge_key(self):
        old = ("d: &d\n  resources:\n    requests:\n      memory: 4Gi\napp:\n  <<: *d\n")
        new = old + "  resources:\n    requests:\n      memory: 800Mi\n"
        self.fails("anchor, alias, tag", old, new, "app/resources/requests/memory=800Mi", live="700Mi", code=2)

    # memory, value added
    def test_added_memory(self):
        self.passes(SUB + ": 768Mi running -> 800Mi", BASE, WITH_SUB, f"{SUB}=800Mi", live="768Mi")

    def test_added_into_empty_mapping(self):
        old = BASE.replace("      enabled: true\n", "      enabled: true\n      resources: {}\n")
        new = old.replace("      resources: {}\n", SUB_BLOCK)
        self.fails("may only change its value", old, new, f"{SUB}=800Mi", live="768Mi")

    def test_added_over_null(self):
        old = BASE.replace("      enabled: true\n", "      enabled: true\n      resources:\n")
        new = old.replace("      resources:\n", SUB_BLOCK)
        self.tree_fails("is set to something else", old, new, f"{SUB}=800Mi", live="768Mi")

    def test_added_memory_needs_live(self):
        self.fails("--live is required", BASE, WITH_SUB, f"{SUB}=800Mi", live=NO_LIVE)

    def test_added_memory_below_live(self):
        self.fails("memory must go up", BASE, WITH_SUB, f"{SUB}=800Mi", live="1Gi")

    def test_live_memory_without_unit(self):
        self.fails("--live is required", BASE, WITH_SUB, f"{SUB}=800Mi", live="768")

    def test_live_cpu_without_unit(self):
        old = BASE.replace("        cpu: 100m\n        memory: 1024M", "        memory: 1024M")
        new = old.replace("        memory: 1024M", "        cpu: 8\n        memory: 1024M")
        self.fails("--live is required", old, new, f"{CPU}=8", live="100")

    def test_added_with_a_second_key(self):
        new = BASE.replace("      realm:", SUB_BLOCK + "        limits:\n          memory: 1Gi\n      realm:")
        self.tree_fails("more than the one key", BASE, new, f"{SUB}=800Mi", live="768Mi")

    def test_added_block_takes_over_siblings(self):
        new = BASE.replace("      enabled: true\n", "      resources:\n        requests:\n          memory: 800Mi\n  ")
        code, out = run(BASE, new, f"{SUB}=800Mi", live="768Mi")
        self.assertNotEqual(code, 0, out)

    # cpu
    def test_cpu_lowered(self):
        self.passes(CPU + ": 100m (running 100000m) -> 10m", BASE, BASE.replace("cpu: 100m", "cpu: 10m"), f"{CPU}=10m")

    def test_cpu_lowered_with_equal_cpu_limit_only(self):
        old = BASE.replace("cpu: 1000m", "cpu: 100m")
        new = old.replace("cpu: 100m\n        memory: 1024M", "cpu: 10m\n        memory: 1024M")
        self.passes("GUARD PASSED", old, new, f"{CPU}=10m")

    def test_cpu_added(self):
        old = BASE.replace("        cpu: 100m\n        memory: 1024M", "        memory: 1024M")
        new = old.replace("        memory: 1024M", "        cpu: 10m\n        memory: 1024M")
        self.passes("100m running -> 10m", old, new, f"{CPU}=10m", live="100m")

    def test_cpu_with_null_cpu_limit(self):
        old = BASE.replace("cpu: 1000m", "cpu: null")
        self.passes("GUARD PASSED", old, old.replace("cpu: 100m", "cpu: 10m"), f"{CPU}=10m")

    def test_cpu_raised(self):
        self.fails("CPU must go down", BASE, BASE.replace("cpu: 100m", "cpu: 8"), f"{CPU}=8")

    def test_cpu_zero(self):
        self.fails("CPU must go down", BASE, BASE.replace("cpu: 100m", "cpu: 0"), f"{CPU}=0")

    def test_cpu_limit_refused(self):
        self.fails("only a path ending in", BASE, BASE.replace("cpu: 1000m", "cpu: 500m"),
                   "data/values/resources/limits/cpu=500m")

    def test_cpu_guaranteed(self):
        new = PLAIN.replace("cpu: 100m", "cpu: 50m", 1)
        self.fails("Guaranteed", PLAIN, new, "resources/requests/cpu=50m")

    def test_cpu_guaranteed_flow_limits(self):
        old = "resources:\n  requests:\n    cpu: 100m\n    memory: 1Gi\n  limits: {cpu: 100m, memory: 1Gi}\n"
        self.fails("Guaranteed", old, old.replace("cpu: 100m\n", "cpu: 10m\n", 1), "resources/requests/cpu=10m")

    def test_cpu_guaranteed_alias_limits(self):
        old = "l: &l\n  cpu: 100m\n  memory: 1Gi\nresources:\n  requests:\n    cpu: 100m\n    memory: 1Gi\n  limits: *l\n"
        new = old.replace("    cpu: 100m\n", "    cpu: 10m\n")
        self.fails("anchor, alias, tag", old, new, "resources/requests/cpu=10m", code=2)

    def test_cpu_guaranteed_quoted_limit_keys(self):
        old = PLAIN.replace("  limits:\n    cpu", '  limits:\n    "cpu"').replace("    memory: 1Gi\n", '    "memory": 1Gi\n')
        new = old.replace("    cpu: 100m", "    cpu: 10m", 1)
        self.fails("Guaranteed", old, new, "resources/requests/cpu=10m")

    def test_cpu_guaranteed_by_defaulted_requests(self):
        old = "resources:\n  limits:\n    cpu: 1\n    memory: 1Gi\n"
        new = old + "  requests:\n    cpu: 10m\n"
        self.fails("Guaranteed", old, new, "resources/requests/cpu=10m", live="1000m")

    # shapes of real files
    def test_dotted_configmap_key(self):
        old = BASE.replace("  values: |", "  values.yaml: |")
        self.passes("GUARD PASSED", old, old.replace("1024M", "1400Mi"),
                    "data/values.yaml/resources/requests/memory=1400Mi")

    def test_component_under_resources(self):
        old = "resources:\n  main:\n    requests:\n      memory: 1Gi\n"
        self.passes("GUARD PASSED", old, old.replace("1Gi", "2Gi"), "resources/main/requests/memory=2Gi")

    def test_second_manifest(self):
        cm = ("data:\n  values: |\n    resources:\n      requests:\n        cpu: 100m\n"
              "        memory: 1Gi\n      limits:\n        cpu: 100m\n        memory: 1Gi\n"
              "kind: ConfigMap\n")
        old = cm + "---\n" + cm.replace("100m", "200m").replace("1Gi", "3Gi")
        self.fails("Guaranteed", old, old.replace("cpu: 200m", "cpu: 20m", 1), f"{CPU}=20m")
        old = cm + "---\n" + cm.replace("1Gi", "3Gi", 1).replace("memory: 1Gi", "memory: 8Gi")
        self.passes("3Gi (running 1Mi) -> 4Gi", old, old.replace("3Gi", "4Gi"), f"{MEM}=4Gi")
        old = "kind: X\n" + PLAIN.replace("cpu: 100m", "cpu: 50m", 1)
        self.fails("has to lead into the values string", old, old.replace("50m", "10m"),
                   "resources/requests/cpu=10m")

    def test_value_in_a_list(self):
        old = "containers:\n  - name: a\n    resources:\n      requests:\n        memory: 64Mi\n"
        self.fails("is set to something else",
                   old, old.replace("64Mi", "96Mi"), "containers/resources/requests/memory=96Mi")

    def test_value_in_a_string_block(self):
        old = "extraConfig: |\n  resources:\n    requests:\n      memory: 1Gi\n"
        self.fails("is set to something else", old, old.replace("1Gi", "2Gi"),
                   "extraConfig/resources/requests/memory=2Gi")

    def test_values_string_of_a_non_configmap(self):
        old = BASE.replace("kind: ConfigMap", "kind: Secret")
        self.fails("has to lead into the values string", old, old.replace("1024M", "1400Mi"), f"{MEM}=1400Mi")


if __name__ == "__main__":
    unittest.main()
