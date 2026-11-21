"""Static server for the landing preview: 127.0.0.1:3102, only the tailnet owner gets in (like web/proxy.ts).
`tailscale serve` sets Tailscale-User-Login on every proxied request; OWNER comes from ./run. Fails closed."""
import functools, http.server, os, sys

OWNER = os.environ.get("CONTROL_OWNER", "")


class Handler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if not OWNER or self.headers.get("Tailscale-User-Login") != OWNER:
            self.send_error(403, "forbidden")
            return
        super().do_GET()

    do_HEAD = do_GET


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 3102
    here = os.path.dirname(os.path.abspath(__file__))
    http.server.ThreadingHTTPServer(("127.0.0.1", port), functools.partial(Handler, directory=here)).serve_forever()
