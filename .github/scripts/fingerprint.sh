#!/usr/bin/env bash
set -euo pipefail

# Public reports and certificates are outputs. Only inputs to the search
# contribute to the cursor identity. Keep this list shared with the reporter.
git ls-files --stage -z -- . ':(exclude)*.md' ':(exclude).github/**' ':(exclude)resultados/**' |
  sha256sum | cut -d' ' -f1
