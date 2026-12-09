#!/usr/bin/env bash
# Toolchain trust: acquire Terraform and the AWS provider for linux_amd64 from the official
# HashiCorp release host, authenticate both checksum lists with standard GnuPG in an isolated
# keyring, reconcile them with the recorded values and the committed lock file, and only then
# unpack Terraform and place the provider archive in a local packed filesystem mirror.
# Nothing downloaded here is executed by this script.
# Usage: bash ci/verify-toolchain.sh
set -euo pipefail

cd "$(dirname "$0")/.."
. ci/lib.sh
. ci/expected.sh

require_linux_x86_64

WORK="${PBD_CI_WORK:-${RUNNER_TEMP:?RUNNER_TEMP or PBD_CI_WORK must be set}/pbd-ci}/toolchain"
DL="$WORK/download"
MIRROR="$WORK/provider-mirror"
LOCK="terraform/.terraform.lock.hcl"
rm -rf "$WORK"
mkdir -p "$DL" "$WORK/bin" "$MIRROR/$AWS_PROVIDER_SOURCE"

TF_SUMS="terraform_${TERRAFORM_VERSION}_SHA256SUMS"
TF_SIG="${TF_SUMS}.${HASHICORP_SIG_SUFFIX}.sig"
TF_ZIP="terraform_${TERRAFORM_VERSION}_linux_amd64.zip"
AWS_SUMS="terraform-provider-aws_${AWS_PROVIDER_VERSION}_SHA256SUMS"
AWS_SIG="${AWS_SUMS}.${HASHICORP_SIG_SUFFIX}.sig"
AWS_ZIP="terraform-provider-aws_${AWS_PROVIDER_VERSION}_linux_amd64.zip"

# fetch <https url> <output file>: official hosts only, HTTPS only, no redirects, HTTP 200 only.
fetch() {
  local url="$1" out="$2" meta
  case "$url" in
    https://releases.hashicorp.com/*|https://www.hashicorp.com/*) ;;
    *) fail "refused: not an official distribution host: $url" ;;
  esac
  meta="$(env -i PATH=/usr/bin:/bin HOME="$WORK" /usr/bin/curl -q --silent --show-error \
    --proto '=https' --tlsv1.2 --max-redirs 0 --max-time 600 \
    --output "$out" --write-out '%{http_code} %{size_download} %{url_effective}' "$url")" \
    || fail "download failed: $url"
  note "fetched: http_code,bytes,url = ${meta}  sha256 = $(sha256_of "$out")"
  [ "${meta%% *}" = "200" ] || fail "unexpected HTTP status for $url"
}

note "## 1. standard GnuPG"
command -v gpg >/dev/null 2>&1 || fail "gpg is not available; the trust check cannot be performed"
gpg --version | head -n 2

note ""
note "## 2. acquire the signing key, checksum lists and detached signatures"
fetch "$HASHICORP_KEY_URL" "$DL/hashicorp-pgp-key.txt"
fetch "$TERRAFORM_RELEASE_URL/$TF_SUMS" "$DL/$TF_SUMS"
fetch "$TERRAFORM_RELEASE_URL/$TF_SIG" "$DL/$TF_SIG"
fetch "$AWS_PROVIDER_RELEASE_URL/$AWS_SUMS" "$DL/$AWS_SUMS"
fetch "$AWS_PROVIDER_RELEASE_URL/$AWS_SIG" "$DL/$AWS_SIG"

key_sha="$(sha256_of "$DL/hashicorp-pgp-key.txt")"
if [ "$key_sha" = "$NOTED_KEY_FILE_SHA256" ]; then
  note "[OK] key file SHA-256 equals the copy retrieved on 2026-12-09: $key_sha"
else
  note "[NOTE] key file SHA-256 $key_sha differs from the copy retrieved on 2026-12-09 ($NOTED_KEY_FILE_SHA256). Not a failure: the primary fingerprint is the trust anchor."
fi

note ""
note "## 3. isolated keyring"
GNUPGHOME="$(mktemp -d "$WORK/gnupg.XXXXXX")"
export GNUPGHOME
chmod 700 "$GNUPGHOME"
trap 'gpgconf --homedir "$GNUPGHOME" --kill all >/dev/null 2>&1 || true' EXIT
GPG=(gpg --batch --no-tty --no-options --homedir "$GNUPGHOME" --disable-dirmngr --no-auto-key-retrieve)

"${GPG[@]}" --import "$DL/hashicorp-pgp-key.txt"
"${GPG[@]}" --with-colons --fingerprint --list-keys >"$WORK/keyring.colons"
"${GPG[@]}" --fingerprint --list-keys

primaries="$(grep -c '^pub:' "$WORK/keyring.colons" || true)"
[ "$primaries" = "1" ] || fail "expected exactly one primary key in the isolated keyring, found $primaries"
primary_fpr="$(awk -F: '$1 == "pub" { seen = 1; next } seen && $1 == "fpr" { print $10; exit }' "$WORK/keyring.colons")"
require_equal "primary-key fingerprint in the keyring" "$primary_fpr" "$HASHICORP_PRIMARY_FPR"
primary_validity="$(awk -F: '$1 == "pub" { print $2; exit }' "$WORK/keyring.colons")"
case "$primary_validity" in
  e|r|i|d|n) fail "primary key is expired, revoked, invalid or disabled (validity field: $primary_validity)" ;;
esac
note "[OK] primary key is not marked expired, revoked, invalid or disabled (validity field: ${primary_validity:-empty})"

# verify_detached <label> <signature> <signed file>
verify_detached() {
  local label="$1" sig="$2" data="$3" rc=0
  local status="$WORK/gpg-status-${label}.txt"
  "${GPG[@]}" --status-fd 3 --verify "$sig" "$data" 3>"$status" >"$WORK/gpg-output-${label}.txt" 2>&1 || rc=$?
  cat "$WORK/gpg-output-${label}.txt"
  cat "$status"
  note "[gpg exit status: $rc]"
  [ "$rc" = "0" ] && check_gpg_status "$status" "$HASHICORP_PRIMARY_FPR"
}

note ""
note "## 4. detached signatures"
note "### $TF_SIG"
verify_detached terraform "$DL/$TF_SIG" "$DL/$TF_SUMS" \
  || fail "the Terraform checksum list is not validly signed by a key of $HASHICORP_PRIMARY_FPR"
note "[OK] VALIDSIG, primary $HASHICORP_PRIMARY_FPR, signing key $(signing_key_of "$WORK/gpg-status-terraform.txt")"
note "### $AWS_SIG"
verify_detached aws-provider "$DL/$AWS_SIG" "$DL/$AWS_SUMS" \
  || fail "the AWS provider checksum list is not validly signed by a key of $HASHICORP_PRIMARY_FPR"
note "[OK] VALIDSIG, primary $HASHICORP_PRIMARY_FPR, signing key $(signing_key_of "$WORK/gpg-status-aws-provider.txt")"

note "### negative control: the same signature over an altered copy must be rejected"
sed '1s/^./X/' "$DL/$TF_SUMS" >"$WORK/altered-SHA256SUMS"
if cmp -s "$DL/$TF_SUMS" "$WORK/altered-SHA256SUMS"; then
  fail "negative control could not alter the checksum list"
fi
if verify_detached negative-control "$DL/$TF_SIG" "$WORK/altered-SHA256SUMS"; then
  fail "negative control was accepted; the signature gate is not effective"
fi
note "[OK] altered copy rejected"

note ""
note "## 5. reconcile the authenticated lists with the recorded values"
require_equal "$TF_SUMS SHA-256" "$(sha256_of "$DL/$TF_SUMS")" "$EXPECT_TF_SUMS_SHA256"
require_equal "$TF_SIG SHA-256" "$(sha256_of "$DL/$TF_SIG")" "$EXPECT_TF_SIG_SHA256"
require_equal "$AWS_SUMS SHA-256" "$(sha256_of "$DL/$AWS_SUMS")" "$EXPECT_AWS_SUMS_SHA256"
require_equal "$AWS_SIG SHA-256" "$(sha256_of "$DL/$AWS_SIG")" "$EXPECT_AWS_SIG_SHA256"

entry="$(list_entry "$DL/$TF_SUMS" "terraform_${TERRAFORM_VERSION}_darwin_arm64.zip")" || fail "no single darwin_arm64 entry in $TF_SUMS"
require_equal "authenticated list entry, Terraform darwin_arm64 ZIP" "$entry" "$EXPECT_TF_DARWIN_ARM64_ZIP"
entry="$(list_entry "$DL/$AWS_SUMS" "terraform-provider-aws_${AWS_PROVIDER_VERSION}_darwin_arm64.zip")" || fail "no single darwin_arm64 entry in $AWS_SUMS"
require_equal "authenticated list entry, AWS provider darwin_arm64 ZIP" "$entry" "$EXPECT_AWS_DARWIN_ARM64_ZIP"
aws_linux="$(list_entry "$DL/$AWS_SUMS" "$AWS_ZIP")" || fail "no single linux_amd64 entry in $AWS_SUMS"
require_equal "authenticated list entry, AWS provider linux_amd64 ZIP" "$aws_linux" "$EXPECT_AWS_LINUX_AMD64_ZIP"
tf_linux="$(list_entry "$DL/$TF_SUMS" "$TF_ZIP")" || fail "no single linux_amd64 entry in $TF_SUMS"
note "authenticated list entry, Terraform linux_amd64 ZIP: $tf_linux"

note ""
note "## 6. committed provider lock file"
require_equal "$LOCK SHA-256" "$(sha256_of "$LOCK")" "$EXPECT_LOCK_SHA256"
[ "$(grep -c '^provider "' "$LOCK")" = "1" ] || fail "the lock file must pin exactly one provider"
grep -Fqx "provider \"$AWS_PROVIDER_SOURCE\" {" "$LOCK" || fail "the lock file does not pin $AWS_PROVIDER_SOURCE"
grep -Eq "^  version += \"${AWS_PROVIDER_VERSION//./\\.}\"\$" "$LOCK" || fail "the lock file does not pin version $AWS_PROVIDER_VERSION"
grep -Eo '"zh:[0-9a-f]{64}"' "$LOCK" | tr -d '"' | cut -c4- | sort >"$WORK/lock-zh.txt"
awk '{ print $1 }' "$DL/$AWS_SUMS" | sort >"$WORK/list-sha256.txt"
cmp "$WORK/lock-zh.txt" "$WORK/list-sha256.txt" \
  || fail "the zh: hashes in the lock file differ from the authenticated provider checksum list"
note "[OK] the $(wc -l <"$WORK/lock-zh.txt" | tr -d ' ') zh: hashes in the lock file equal the authenticated provider checksum list"
grep -Fqx "$aws_linux" "$WORK/lock-zh.txt" || fail "the lock file does not contain the linux_amd64 provider checksum"
note "[OK] the lock file contains zh:$aws_linux"

note ""
note "## 7. acquire and verify the linux_amd64 archives"
fetch "$TERRAFORM_RELEASE_URL/$TF_ZIP" "$DL/$TF_ZIP"
require_equal "$TF_ZIP SHA-256 against its authenticated list entry" "$(sha256_of "$DL/$TF_ZIP")" "$tf_linux"
fetch "$AWS_PROVIDER_RELEASE_URL/$AWS_ZIP" "$DL/$AWS_ZIP"
require_equal "$AWS_ZIP SHA-256 against its authenticated list entry" "$(sha256_of "$DL/$AWS_ZIP")" "$aws_linux"

note ""
note "## 8. unpack Terraform and build the local packed provider mirror"
unzip -Z1 "$DL/$TF_ZIP" | sort >"$WORK/terraform-zip-entries.txt"
cat "$WORK/terraform-zip-entries.txt"
grep -Fqx "terraform" "$WORK/terraform-zip-entries.txt" || fail "the Terraform archive has no terraform entry"
if grep -Fvxq -e "terraform" -e "LICENSE.txt" "$WORK/terraform-zip-entries.txt"; then
  fail "the Terraform archive holds an unexpected entry"
fi
unzip -q -o "$DL/$TF_ZIP" terraform -d "$WORK/bin"
chmod 0755 "$WORK/bin/terraform"
note "terraform executable SHA-256 (linux_amd64, recorded, no historical value): $(sha256_of "$WORK/bin/terraform")"

# Packed layout: <mirror>/<hostname>/<namespace>/<type>/terraform-provider-<type>_<version>_<os>_<arch>.zip
cp "$DL/$AWS_ZIP" "$MIRROR/$AWS_PROVIDER_SOURCE/$AWS_ZIP"
require_equal "provider archive in the mirror" "$(sha256_of "$MIRROR/$AWS_PROVIDER_SOURCE/$AWS_ZIP")" "$aws_linux"

# Local-only CLI configuration: the filesystem mirror and nothing else. No registry fallback.
cat >"$WORK/local.tfrc" <<TFRC
disable_checkpoint = true
provider_installation {
  filesystem_mirror {
    path    = "$MIRROR"
    include = ["$AWS_PROVIDER_SOURCE"]
  }
  direct {
    exclude = ["*/*/*"]
  }
}
TFRC
cat "$WORK/local.tfrc"

note ""
note "RESULT: toolchain trust check passed (GnuPG signatures, recorded values, lock file, archives)"
