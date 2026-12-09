# Shared helpers for the ci/*.sh scripts. Sourced, not executed.

fail() {
  printf 'FAIL: %s\n' "$*" >&2
  exit 1
}

note() {
  printf '%s\n' "$*"
}

require_linux_x86_64() {
  local system machine
  system="$(uname -s)"
  machine="$(uname -m)"
  if [ "$system" != "Linux" ] || [ "$machine" != "x86_64" ]; then
    fail "this check requires Linux x86_64; found ${system} ${machine}"
  fi
  note "[OK] platform: ${system} ${machine}"
}

sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | cut -d' ' -f1
  else
    shasum -a 256 "$1" | cut -d' ' -f1
  fi
}

# require_equal <label> <observed> <expected>
require_equal() {
  if [ -n "$2" ] && [ "$2" = "$3" ]; then
    printf '[OK] %s: %s\n' "$1" "$2"
  else
    printf '[MISMATCH] %s: observed %s, expected %s\n' "$1" "${2:-<empty>}" "$3" >&2
    exit 1
  fi
}

# list_entry <SHA256SUMS file> <file name>
# Prints the SHA-256 recorded for exactly that file name. Fails unless there is exactly one
# such line and its first field is 64 lowercase hexadecimal characters.
list_entry() {
  awk -v name="$2" '
    $2 == name { n++; value = $1 }
    END {
      if (n != 1 || value !~ /^[0-9a-f]+$/ || length(value) != 64) exit 1
      print value
    }' "$1"
}

# check_gpg_status <status file> <expected primary-key fingerprint>
# Decides from GnuPG machine-readable status lines (--status-fd), not from human-readable text.
# Accepts only: no failure status of any kind, exactly one GOODSIG, and exactly one VALIDSIG for
# a binary document signature whose primary-key fingerprint field equals the expected value.
# GnuPG reports an expired signature, an expired key and a revoked key as EXPSIG, EXPKEYSIG and
# REVKEYSIG in place of GOODSIG; a signer that is not in the keyring gives ERRSIG and NO_PUBKEY.
check_gpg_status() {
  local status="$1" want="$2" primary
  [ -s "$status" ] || return 1
  if grep -Eq '^\[GNUPG:\] (BADSIG|ERRSIG|EXPSIG|EXPKEYSIG|REVKEYSIG|NO_PUBKEY|NODATA|FAILURE)( |$)' "$status"; then
    return 1
  fi
  [ "$(grep -c '^\[GNUPG:\] GOODSIG ' "$status")" = "1" ] || return 1
  [ "$(grep -c '^\[GNUPG:\] VALIDSIG ' "$status")" = "1" ] || return 1
  # [GNUPG:] VALIDSIG <signing-key-fpr> <date> <timestamp> <expires> <version> <reserved>
  #          <pubkey-algo> <hash-algo> <sig-class> <primary-key-fpr>
  primary="$(awk '$2 == "VALIDSIG" && NF == 12 && $11 == "00" { print $12 }' "$status")"
  [ -n "$primary" ] && [ "$primary" = "$want" ]
}

# signing_key_of <status file>: fingerprint of the (sub)key that made the signature.
signing_key_of() {
  awk '$2 == "VALIDSIG" { print $3 }' "$1"
}
