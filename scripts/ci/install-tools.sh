#!/usr/bin/env bash
set -euo pipefail

tool=${1:?Specify actionlint, sam or syft}
case "$(uname -s):$(uname -m):$tool" in
  Linux:x86_64:actionlint) repo=rhysd/actionlint; version=1.7.12; asset=actionlint_1.7.12_linux_amd64.tar.gz; hash=8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8 ;;
  Darwin:arm64:actionlint) repo=rhysd/actionlint; version=1.7.12; asset=actionlint_1.7.12_darwin_arm64.tar.gz; hash=aba9ced2dee8d27fecca3dc7feb1a7f9a52caefa1eb46f3271ea66b6e0e6953f ;;
  Linux:x86_64:syft) repo=anchore/syft; version=1.58.0; asset=syft_1.58.0_linux_amd64.tar.gz; hash=8bf6b1b9f1cd0b9eaca595f8f4b45f5d2815850a5b0f78d31fac0023772d24e8 ;;
  Darwin:arm64:syft) repo=anchore/syft; version=1.58.0; asset=syft_1.58.0_darwin_arm64.tar.gz; hash=24818be31c9473ad791e80802412e0942da8a2747facb53432b0c3053a699053 ;;
  Linux:x86_64:sam) repo=aws/aws-sam-cli; version=1.176.0; asset=aws-sam-cli-linux-x86_64.zip; hash=6336cb2bda82e4e7ee4dcf986453fea2b314cdbabc1854595c3539e4061ec1dc ;;
  *) printf 'Unsupported tool/platform: %s\n' "$tool" >&2; exit 1 ;;
esac
tool_dir="$PWD/.ci/tools"
mkdir -p "$tool_dir/bin" "$tool_dir/downloads"
archive="$tool_dir/downloads/$asset"
curl --fail --silent --show-error --location --retry 3 --proto '=https' \
  "https://github.com/$repo/releases/download/v$version/$asset" --output "$archive"
printf '%s  %s\n' "$hash" "$archive" | shasum -a 256 --check
if [[ "$tool" == sam ]]; then
  mkdir -p "$tool_dir/sam-installer"
  unzip -qo "$archive" -d "$tool_dir/sam-installer"
  "$tool_dir/sam-installer/install" --install-dir "$tool_dir/sam" --bin-dir "$tool_dir/bin"
else
  tar -xzf "$archive" -C "$tool_dir/bin" "$tool"
fi
if [[ -n "${GITHUB_PATH:-}" ]]; then
  printf '%s\n' "$tool_dir/bin" >> "$GITHUB_PATH"
fi
