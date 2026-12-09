#!/bin/sh
# Install a git pre-commit hook that runs the privacy check before every commit.
set -e
cd "$(dirname "$0")/.."
hook=.git/hooks/pre-commit
printf '#!/bin/sh\npython3 scripts/privacy_check.py || { echo "Commit blocked by privacy check."; exit 1; }\n' > "$hook"
chmod +x "$hook"
echo "Installed $hook"
