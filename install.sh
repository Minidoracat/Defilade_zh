#!/bin/bash
# Keep the published command stable even when GitHub caches this launcher.
url="https://api.github.com/repos/Minidoracat/Defilade_zh/contents/scripts/install.sh?ref=main&t=$(date +%s)-$$"
reply=$(curl -sS --connect-timeout 10 --max-time 30 -H 'Accept: application/vnd.github.raw+json' -w '\n%{http_code}' "$url") || exit 1
status=${reply##*$'\n'}
case "$status" in
    200) installer=${reply%$'\n'*} ;;
    403|429)
        echo 'GitHub API unavailable. GitHub Raw may serve a cached installer.' >&2
        installer=$(curl -fsS --connect-timeout 10 --max-time 30 https://raw.githubusercontent.com/Minidoracat/Defilade_zh/main/scripts/install.sh) || exit 1 ;;
    *) echo "Defilade_zh: GitHub HTTP $status. Please retry." >&2; exit 1 ;;
esac
if [[ ${installer%$'\n'} != *$'\n# Defilade_zh install.sh EOF' ]]; then
    echo 'Defilade_zh: incomplete or invalid installer. Please retry.' >&2
    exit 1
fi
/bin/bash -c "$installer" _ "$@"
