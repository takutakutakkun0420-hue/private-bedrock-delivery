# Pinned comparison values for the CI trust and acceptance checks. Sourced by the ci/*.sh scripts.
# The SHA-256 values are the ones recorded when the toolchain was first acquired on 2026-12-09
# (macOS arm64). They are historical comparison values: a mismatch fails the job. Do not edit
# them to make a run pass.

TERRAFORM_VERSION="1.17.3"
AWS_PROVIDER_VERSION="6.75.0"
AWS_PROVIDER_SOURCE="registry.terraform.io/hashicorp/aws"

# Official distribution sources. Nothing is fetched from any other host.
HASHICORP_KEY_URL="https://www.hashicorp.com/.well-known/pgp-key.txt"
TERRAFORM_RELEASE_URL="https://releases.hashicorp.com/terraform/${TERRAFORM_VERSION}"
AWS_PROVIDER_RELEASE_URL="https://releases.hashicorp.com/terraform-provider-aws/${AWS_PROVIDER_VERSION}"

# Trust anchor: primary-key fingerprint of the HashiCorp Security key.
HASHICORP_PRIMARY_FPR="C874011F0AB405110D02105534365D9472D7468F"
# Key ID suffix HashiCorp uses in the detached-signature file name.
HASHICORP_SIG_SUFFIX="72D7468F"

# Checksum lists and their detached signatures.
EXPECT_TF_SUMS_SHA256="92ec4765278c56e0bdb4c2bfca371ecae68893987fc9d84df69d272e2732896b"
EXPECT_TF_SIG_SHA256="0ebc5bf7cf0ee67c99dbd555620d3764d18534e3410ea5c3170792c858408d6b"
EXPECT_AWS_SUMS_SHA256="dcee8b096393d4b3ac78ec54e69044dd06d3dd54326a8236a713161e0f59c10f"
EXPECT_AWS_SIG_SHA256="ac2d88852bc4dabd204fa6fe16731a9f7eb078ab6ce2cbe9050d6576f26a2080"

# Package checksums that the authenticated lists must contain.
EXPECT_TF_DARWIN_ARM64_ZIP="1ec818694f4905a016f34daf131ea6e8a058d1c8fb031eca3b63a19d1f22d184"
EXPECT_AWS_DARWIN_ARM64_ZIP="293b633822e6340a9b2678d9961f403cd3600351632c9fe6f39d19bc81fc38a2"
EXPECT_AWS_LINUX_AMD64_ZIP="6b59582cebdf72fbd59bb5d857c2e6c9e1621d3e6aac0ebd74ec86616de80c6a"

# The committed dependency lock file.
EXPECT_LOCK_SHA256="09586f80978bed8bae26ed275a558f5a804b6b5e569397b85cab049a8e65447a"

# Informational only: the key file as retrieved on 2026-12-09. HashiCorp may republish the file
# (for example with an extended expiry), so a difference is reported and does not fail the job.
# The fingerprint above is the trust anchor.
NOTED_KEY_FILE_SHA256="c2f5bc1163bd8d15a711616b587bcede212d045a5b8b52df01c74095897cd065"
