#!/bin/sh
# Git supplies sh on Windows. Probe without consuming the hook's stdin.
set -eu
case "$(uname -s)" in
    MINGW*|MSYS*|CYGWIN*) candidates="python py python3" ;;
    *) candidates="python3 python" ;;
esac
for bin in $candidates; do
    command -v "$bin" >/dev/null 2>&1 || continue
    if "$bin" -ISB -c 'import sys; sys.exit(sys.version_info < (3, 10))' </dev/null 2>/dev/null; then
        if [ "$#" -eq 1 ]; then
            case "$1" in
                .harness/guard.py|.harness/loop.py|.harness/stop.py)
                    set -- .harness/components.py "$1" ;;
            esac
        fi
        exec "$bin" -ISB -X utf8 "$@"
    fi
done
echo 'Overstack requires Python 3.10+ on PATH. Install Python and restart your agent.' >&2
exit 2
