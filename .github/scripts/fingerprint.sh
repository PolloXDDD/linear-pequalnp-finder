#!/usr/bin/env bash
set -euo pipefail

# Public reports and certificates are outputs. This identity is shared by
# the batch runner and reporter, including when they check older revisions.
version=$(git ls-files --stage -z -- . ':(exclude)*.md' ':(exclude).github/**' ':(exclude)resultados/**' |
  sha256sum | cut -d' ' -f1)

# The first C++ release reads and writes exactly the v1 cursors from b14170a.
# Alias only that tested tree. Future engine changes get a fresh identity.
if [[ $version == 012183f1edf3aa29671e8fdcb7f68ec7908b91f969da5a59e25630e129aa6c6f ]]; then
  version=b7bd68ecc531279809dd00745d10d6419f22079990408b7dc88cbaad88002b77
fi
# The loop fix changes neither the VM semantics nor cursor schema; it
# recognizes a proven nonhalting ticket and migrates its exact v1 snapshot.
if [[ $version == 11314a3c20d29670add87c126cc701f0b8f1a372fe37eb503fcb737858e52c38 ]]; then
  version=b7bd68ecc531279809dd00745d10d6419f22079990408b7dc88cbaad88002b77
fi
echo "$version"
