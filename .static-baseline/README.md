# Static analysis baseline

Run `PATH=<static-tools-bin>:$PATH bash scripts/check_static.sh`. CI installs ruff 0.17.1, mypy 2.4.0 and shellcheck-py 0.11.0.1, then runs the check in a network namespace before pytest.

Each JSON object is a multiset of `file:code:message` diagnostics. Counts prevent a second identical diagnostic in the same file from slipping through. Line movement does not matter. New findings fail and name the affected file, rule and diagnostic. Missing tools and analyzer failures fail closed. Removed findings are reported; shrink their baseline entries in the fixing commit to prevent reintroduction.

`--write-baseline` is an explicit maintainer operation for reviewing existing debt, not a CI action or a way to hide new errors. Do not run it to make a new failure green without fixing the finding.

Mypy checks repository source with `--no-site-packages --ignore-missing-imports` so optional third-party packages installed on an operator's machine do not change the debt list compared with CI. Third-party types are intentionally not checked. Repository imports and internal type mismatches still are. This is an explicit coverage limit, not a replacement for dependency-aware type checking.
