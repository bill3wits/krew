# Network guard for the Krew outcall test (scratch only; run it with PYTHONPATH=<this folder>, NETGUARD_LOG=<file>, NETGUARD_ROOT=<hermes checkout path>). Logs every NON-loopback connect / name lookup /
# outside-fetching subprocess, with the first Hermes frames of the stack, and REFUSES it. Loopback is allowed
# and logged separately (kind LOOP) so the brain call is visible.
import os, sys, socket, traceback, subprocess, time, json
ROOT = os.environ.get('NETGUARD_ROOT', 'hermes-agent')   # a path piece that marks Hermes's own files in a stack
LOG = os.environ.get("NETGUARD_LOG")
def _log(kind, what):
    if not LOG: return
    try:
        fr = [f"{os.path.relpath(f.filename, ROOT) if ROOT in f.filename else os.path.basename(f.filename)}:{f.lineno}:{f.name}"
              for f in traceback.extract_stack()[:-2] if ROOT in f.filename][-4:]
        with open(LOG, "a") as fh:
            fh.write(json.dumps({"t": round(time.time(), 1), "pid": os.getpid(), "kind": kind, "what": what, "argv": " ".join(sys.argv[:4])[:90], "frames": fr}) + "\n")
    except Exception: pass
def _loop(host):
    h = str(host)
    return h in ("localhost", "::1", "") or h.startswith("127.") or h.startswith("::ffff:127.") or h.startswith("/") or h == "0.0.0.0"
_c = socket.socket.connect; _ce = socket.socket.connect_ex; _ga = socket.getaddrinfo
def _addr(a):
    return a[0] if isinstance(a, tuple) and a else a
def connect(self, address):
    if self.family in (socket.AF_INET, socket.AF_INET6):
        h = _addr(address)
        if not _loop(h):
            _log("BLOCK-connect", f"{h}:{address[1]}"); raise OSError(101, "netguard: non-loopback refused")
        _log("LOOP", f"{h}:{address[1]}")
    return _c(self, address)
def connect_ex(self, address):
    if self.family in (socket.AF_INET, socket.AF_INET6):
        h = _addr(address)
        if not _loop(h):
            _log("BLOCK-connect", f"{h}:{address[1]}"); return 101
    return _ce(self, address)
def getaddrinfo(host, *a, **k):
    if host is not None and not _loop(host):
        _log("BLOCK-dns", str(host)); raise socket.gaierror(socket.EAI_NONAME, "netguard: non-loopback refused")
    return _ga(host, *a, **k)
socket.socket.connect = connect; socket.socket.connect_ex = connect_ex; socket.getaddrinfo = getaddrinfo
_OUT = {"curl", "wget", "npm", "npx", "pnpm", "pip", "pip3", "pipx", "uv", "node", "yarn", "gh"}
_P = subprocess.Popen.__init__
def _local_remote(argv, cwd):
    """`git ls-remote|fetch|pull ... <remote>` where <remote> (a name, resolved through the checkout, or an address) is a
    local path or a file:// address. Part L8: Krew parks the checkout's origin on one, so Hermes's own update lookup
    fails here instead of reaching GitHub."""
    try:
        words = [str(x) for x in argv[1:]]
        sub = next((x for x in words if x in ("fetch", "pull", "ls-remote")), None)
        if sub is None:
            return False
        rest = [x for x in words[words.index(sub) + 1:] if not x.startswith("-")]
        if not rest:
            return False
        target = rest[0]
        if not (target.startswith(("/", "file://")) or "://" in target or "@" in target):
            out = subprocess.run(["git", "remote", "get-url", target], cwd=cwd, capture_output=True, text=True)
            target = out.stdout.strip() if out.returncode == 0 else ""
        return bool(target) and (target.startswith("file://") or target.startswith("/"))
    except Exception:
        return False
def popen(self, args, *a, **k):
    try:
        argv = args if isinstance(args, (list, tuple)) else str(args).split()
        b = os.path.basename(str(argv[0])) if argv else ""
        if argv[1:2] in (['--version'], ['-V']):
            return _P(self, args, *a, **k)   # a local version probe reaches nothing
        if b in _OUT or (b == "git" and any(x in ("fetch", "pull", "clone", "ls-remote", "push") for x in argv[1:4])):
            if b == "git" and _local_remote(argv, k.get("cwd")):
                return _P(self, args, *a, **k)   # the remote is a path on this machine: nothing leaves it
            _log("SPAWN", " ".join(map(str, argv))[:140])
    except Exception: pass
    return _P(self, args, *a, **k)
subprocess.Popen.__init__ = popen
