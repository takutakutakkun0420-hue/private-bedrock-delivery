#!/usr/bin/env bash
# Terraform acceptance on the verified toolchain from ci/verify-toolchain.sh.
# Reads the configuration and native test files first, then runs version, init, fmt, validate
# and test in a fresh environment: empty variables (env -i), isolated HOME, TMPDIR and
# TF_DATA_DIR, empty AWS configuration files, a local-only provider mirror, and a new network
# namespace with no interface other than a down loopback. If that namespace cannot be
# established the script stops; it never falls back to an uncontained run.
# Mocked plans only: no credentials, no AWS request, no apply, no destroy.
# Usage: PYTHON=/path/to/python3 bash ci/terraform-acceptance.sh
set -euo pipefail

cd "$(dirname "$0")/.."
. ci/lib.sh
. ci/expected.sh

require_linux_x86_64

PYTHON="${PYTHON:-python3}"
BASE="${PBD_CI_WORK:-${RUNNER_TEMP:?RUNNER_TEMP or PBD_CI_WORK must be set}/pbd-ci}"
TOOLCHAIN="$BASE/toolchain"
TF="$TOOLCHAIN/bin/terraform"
RUN="$BASE/terraform-run"
LOCK="terraform/.terraform.lock.hcl"
[ -x "$TF" ] && [ -f "$TOOLCHAIN/local.tfrc" ] || fail "verified toolchain not found; run ci/verify-toolchain.sh first"

note "## 1. inspection before execution"
"$PYTHON" -I -B ci/terraform_checks.py static terraform
require_equal "$LOCK SHA-256 before" "$(sha256_of "$LOCK")" "$EXPECT_LOCK_SHA256"

note ""
note "## 2. fresh isolated environment"
rm -rf "$RUN"
mkdir -p "$RUN/home" "$RUN/tmp" "$RUN/data"
: >"$RUN/aws-config-empty"
: >"$RUN/aws-credentials-empty"
uid="$(id -u)"
gid="$(id -g)"
[ "$uid" != "0" ] || fail "refusing to run as root"
ENVIRONMENT=(
  PATH=/usr/bin:/bin
  HOME="$RUN/home"
  TMPDIR="$RUN/tmp"
  LC_ALL=C
  TF_CLI_CONFIG_FILE="$TOOLCHAIN/local.tfrc"
  TF_DATA_DIR="$RUN/data"
  TF_IN_AUTOMATION=1
  TF_INPUT=0
  CHECKPOINT_DISABLE=1
  AWS_CONFIG_FILE="$RUN/aws-config-empty"
  AWS_SHARED_CREDENTIALS_FILE="$RUN/aws-credentials-empty"
  AWS_EC2_METADATA_DISABLED=true
)
printf '%s\n' "${ENVIRONMENT[@]}"

# contained <command...>: new network namespace (root is needed only to create it), then back to
# the unprivileged user with no supplementary groups and no way to regain privileges, then an
# empty environment holding only the variables above.
contained() {
  sudo -n /usr/bin/unshare --net -- \
    /usr/bin/setpriv --reuid="$uid" --regid="$gid" --clear-groups --no-new-privs -- \
    /usr/bin/env -i "${ENVIRONMENT[@]}" "$@"
}

note ""
note "## 3. containment controls"
if ! interfaces="$(contained /bin/sh -c 'tail -n +3 /proc/net/dev | cut -d: -f1 | tr -d " " | sort | tr "\n" " "')"; then
  fail "BLOCKER: a network namespace could not be established; Terraform was not run"
fi
require_equal "network interfaces visible inside the namespace" "$interfaces" "lo "
require_equal "user ID inside the namespace" "$(contained /usr/bin/id -u)" "$uid"
inherited="$(contained /usr/bin/env | grep -Ec '^(AWS_(ACCESS_KEY_ID|SECRET_ACCESS_KEY|SESSION_TOKEN|PROFILE|WEB_IDENTITY_TOKEN_FILE|ROLE_ARN)|ACTIONS_|GITHUB_|TF_VAR_|TF_CLI_ARGS|TF_LOG|HTTPS?_PROXY|https?_proxy)' || true)"
require_equal "credential, proxy, runner or Terraform override variables inside the namespace" "$inherited" "0"
code=0
/usr/bin/curl -q --silent --show-error --max-time 30 --output /dev/null "$TERRAFORM_RELEASE_URL/" || code=$?
require_equal "control request outside the namespace (curl exit status)" "$code" "0"
code=0
contained /usr/bin/curl -q --silent --show-error --max-time 15 --output /dev/null "$TERRAFORM_RELEASE_URL/" || code=$?
note "the same request inside the namespace: curl exit status $code"
[ "$code" != "0" ] || fail "BLOCKER: a network request succeeded inside the namespace; Terraform was not run"
note "[OK] the request that succeeds outside fails inside the namespace"

# tf <log name> <terraform arguments...>: run contained in terraform/, keep and print the output.
tf() {
  local name="$1" code=0
  shift
  note ""
  note "### \$ terraform $*"
  (cd terraform && contained "$TF" "$@") >"$RUN/$name.stdout" 2>"$RUN/$name.stderr" || code=$?
  cat "$RUN/$name.stdout"
  cat "$RUN/$name.stderr" >&2
  note "[exit status: $code]"
  return "$code"
}

note ""
note "## 4. Terraform"
tf version version || fail "terraform version"
grep -Fqx "Terraform v${TERRAFORM_VERSION}" "$RUN/version.stdout" || fail "unexpected Terraform version"
grep -Fqx "on linux_amd64" "$RUN/version.stdout" || fail "unexpected Terraform platform"

tf init init -backend=false -input=false -lockfile=readonly -no-color || fail "terraform init"
grep -Fq "hashicorp/aws v${AWS_PROVIDER_VERSION}" "$RUN/init.stdout" || fail "init did not install hashicorp/aws ${AWS_PROVIDER_VERSION}"

tf fmt fmt -check -recursive -no-color || fail "terraform fmt -check -recursive"
tf validate validate -no-color || fail "terraform validate"

tf test test -no-color || fail "terraform test"
grep -Fqx "Success! 21 passed, 0 failed." "$RUN/test.stdout" || fail "terraform test did not report 21 passed, 0 failed"

# The same command again with machine-readable output: named scenarios and the errored and
# skipped counts, which the human-readable summary line does not state.
tf test-json test -json || fail "terraform test -json"
note ""
note "## 5. named scenarios (terraform test -json)"
"$PYTHON" -I -B ci/terraform_checks.py results "$RUN/test-json.stdout"

note ""
note "## 6. after execution"
require_equal "$LOCK SHA-256 after" "$(sha256_of "$LOCK")" "$EXPECT_LOCK_SHA256"
[ -z "$(ls -A "$RUN/home")" ] || fail "the isolated HOME is not empty after the run"
note "[OK] the isolated HOME is still empty"

note ""
note "RESULT: Terraform acceptance passed (21 mocked plan scenarios on linux_amd64, contained)"
