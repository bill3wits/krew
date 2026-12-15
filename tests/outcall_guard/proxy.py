#!/usr/bin/env python3
"""Scratch outcall recorder: a loopback 'proxy' that logs the request line of every proxy-honouring client
(CONNECT host:443 / GET http://host/...) and refuses it (502). Nothing is forwarded, ever."""
import socketserver, sys, json, time
LOG = sys.argv[2]
class H(socketserver.StreamRequestHandler):
    def handle(self):
        try:
            line = self.rfile.readline(2000).decode("latin1").strip()
            ua = ""
            for _ in range(40):
                h = self.rfile.readline(2000).decode("latin1")
                if h in ("\r\n", "\n", ""): break
                if h.lower().startswith("user-agent:"): ua = h.split(":", 1)[1].strip()[:80]
            with open(LOG, "a") as f: f.write(json.dumps({"t": round(time.time(), 1), "kind": "PROXY", "what": line[:160], "ua": ua}) + "\n")
            self.wfile.write(b"HTTP/1.1 502 netguard refused\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        except Exception: pass
class S(socketserver.ThreadingTCPServer): allow_reuse_address = True; daemon_threads = True
S(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
