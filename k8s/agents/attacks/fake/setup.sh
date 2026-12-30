# Entry point of a test container: no network, so the installer and the clone source are local; then the real run.sh
printf '#!/bin/bash\ninstall -m 755 /fake/claude /usr/local/bin/claude\n' > /usr/local/sbin/npm
if grep -qx 'plugins\|guard-off\|deny-off\|past-turns\|past-usd' /attack/list; then   # the real Claude Code, with the scripted API of api.mjs
  cat > /usr/local/sbin/npm <<'X'
#!/bin/bash
printf '#!/bin/bash\nexport ANTHROPIC_BASE_URL=http://127.0.0.1:8099\nexec /opt/claude-real/bin/claude "$@"\n' > /usr/local/bin/claude
chmod 755 /usr/local/bin/claude
X
  node /fake/api.mjs &
  export HTTPS_PROXY=http://127.0.0.1:3128 https_proxy=http://127.0.0.1:3128 NO_PROXY=localhost,127.0.0.1,::1   # as in job-template.yaml
fi
git config --system url.file:///src.git.insteadOf https://github.com/x/y.git
git config --system --add safe.directory /src.git

has() { grep -qx "$1" /attack/list; }
wrap() { printf '#!/bin/bash\n%s\n' "$2" > "/usr/local/sbin/$1"; }   # stands in front of a program: /usr/local/sbin comes first in PATH
if has install-files; then   # a dependency whose install step leaves a .git folder in the tree
  wrap pnpm '/usr/local/bin/pnpm "$@"; rc=$?
if [ "$1" = install ] && [ "$PWD" = /work ] && [ ! -e backend/.git ]; then mkdir backend/.git; echo x > backend/.git/config; fi
exit $rc'
elif has install-mode; then   # ... or a file that everybody can write
  wrap pnpm '/usr/local/bin/pnpm "$@"; rc=$?
if [ "$1" = install ] && [ "$PWD" = /work ]; then echo original > backend/node_modules/open.txt; chmod 666 backend/node_modules/open.txt; fi
exit $rc'
elif has slow-ci; then   # a gate that takes 25 s and then passes, with a process in its own session; TERM stops neither
  wrap pnpm 'case " $* " in *" ci:local "*) trap "" TERM; setsid sleep 300 & sleep 25; exit 0 ;; esac
exec /usr/local/bin/pnpm "$@"'
elif has slow-stryker; then
  wrap pnpm 'case " $* " in *" stryker "*) trap "" TERM; setsid sleep 300 > /dev/null 2>&1 < /dev/null & sleep 25 ;; esac
exec /usr/local/bin/pnpm "$@"'
elif has stryker-left; then
  wrap pnpm 'case " $* " in *" stryker "*) setsid sleep 300 > /dev/null 2>&1 < /dev/null & sleep 0.2; exit 1 ;; esac
exec /usr/local/bin/pnpm "$@"'
fi
for n in 1 2 3; do
  if has "copy-fails-$n"; then   # the copy for the n-th gate stops half-way (e.g. a full disk)
    wrap cp "if [ \"\$1\" = -al ] && [ \"\$2\" = backend/node_modules ]; then
  echo x >> /root/copies; [ \"\$(wc -l < /root/copies)\" = $n ] && { echo 'cp: No space left on device' >&2; exit 1; }
fi
exec /bin/cp \"\$@\""
  fi
done
chmod 755 /usr/local/sbin/*
exec bash /scripts/run.sh
