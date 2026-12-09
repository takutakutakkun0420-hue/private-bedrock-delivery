#!/usr/bin/env bash
# Python acceptance: the 73 unittest methods and the three synthetic fixtures.
# Usage: PYTHON=/path/to/python3.12 bash ci/python-acceptance.sh     (default interpreter: python3)
# Requires 73 methods run and passed with no failure, error or skip, and for each fixture the
# documented exit status and the exact SHA-256 of the result document.
set -euo pipefail

cd "$(dirname "$0")/.."
. ci/lib.sh

PYTHON="${PYTHON:-python3}"
AS_OF="2026-12-01T10:10:00Z"
EXPECTED_METHODS=73
WORK="${PBD_CI_WORK:-${RUNNER_TEMP:-${TMPDIR:-/tmp}}/pbd-ci}/python"
rm -rf "$WORK"
mkdir -p "$WORK"
export PYTHONDONTWRITEBYTECODE=1

note "## interpreter"
"$PYTHON" -I -c 'import platform, sys; print("executable:", sys.executable); print("version:", sys.version.replace("\n", " ")); print("implementation:", platform.python_implementation(), platform.python_version())'
"$PYTHON" -I -c 'import platform, sys; sys.exit(0 if platform.python_implementation() == "CPython" and sys.version_info[:2] == (3, 12) else 1)' \
  || fail "CPython 3.12 is required"

note ""
note "## \$ python -B -m unittest discover -s tests -v"
code=0
"$PYTHON" -B -m unittest discover -s tests -v >"$WORK/unittest.log" 2>&1 || code=$?
cat "$WORK/unittest.log"
note "[exit status: $code]"
[ "$code" = "0" ] || fail "unittest exited with status $code"
grep -Eq "^Ran ${EXPECTED_METHODS} tests in " "$WORK/unittest.log" \
  || fail "expected exactly ${EXPECTED_METHODS} test methods"
# unittest prints a bare "OK" only when nothing failed, errored, was skipped or was an expected failure.
[ "$(grep -v '^$' "$WORK/unittest.log" | tail -n 1)" = "OK" ] || fail "final unittest line is not a bare OK"
passed="$(grep -c ' \.\.\. ok$' "$WORK/unittest.log" || true)"
[ "$passed" = "$EXPECTED_METHODS" ] || fail "expected ${EXPECTED_METHODS} methods reported ok, found ${passed}"
if grep -Eq ' \.\.\. (FAIL|ERROR|skipped|expected failure|unexpected success)' "$WORK/unittest.log"; then
  fail "a test method failed, errored or was skipped"
fi
note "[OK] ${EXPECTED_METHODS} test methods run, ${passed} passed, 0 failures, 0 errors, 0 skips"

note ""
note "## synthetic fixtures (--as-of ${AS_OF})"
# fixture name, expected exit status, expected SHA-256 of standard output
while read -r name want_code want_hash; do
  code=0
  "$PYTHON" -B acceptance.py --report "fixtures/${name}.json" --as-of "$AS_OF" \
    >"$WORK/${name}.stdout" 2>"$WORK/${name}.stderr" || code=$?
  cat "$WORK/${name}.stderr"
  require_equal "${name} exit status" "$code" "$want_code"
  require_equal "${name} output SHA-256" "$(sha256_of "$WORK/${name}.stdout")" "$want_hash"
done <<'FIXTURES'
accepted 0 d5f4704c4afca7a16d317dcb2dfd5a9f27e2355a9b315d08c92f5d91ba839a6a
wrong-route 1 c2034eed3ac887988b61ca622210d76c52497123e16f455abea560df1fba9a9d
missing-probe 2 3d3d30d3d5d1b5f5ce4ef2ad8e2226604278426b2903d8a512f3388bea2ebb36
FIXTURES

note ""
note "RESULT: Python acceptance passed"
