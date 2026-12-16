"""Control room. Run `python3 server.py` and open http://127.0.0.1:8091"""
import json
import pathlib
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from plant import HERE, RUNS, produce, saver

LOCK, LINE = threading.Lock(), threading.Lock()  # LINE: one order on the line at a time


def orders():
    return json.loads((HERE / "orders.json").read_text())


def state():
    runs = {p.stem: json.loads(p.read_text()) for p in RUNS.glob("*.json")}
    for r in runs.values():
        if r["status"] == "running" and not LINE.locked():  # the plant was switched off mid-run
            r["status"] = "stopped"
    return {"orders": orders(), "runs": runs}


def start(order):
    if not LINE.acquire(blocking=False):
        raise ValueError("The line is busy. Try again when the current order is done.")
    save = saver(order["id"])

    def locked_save(run):
        with LOCK:
            save(run)

    def work():
        try:
            produce(order, save=locked_save)
        finally:
            LINE.release()

    locked_save({"order": order, "status": "running", "station": "plan", "log": [], "fixes": 0})
    threading.Thread(target=work, daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    def send(self, body, kind="application/json", code=200):
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.end_headers()
        self.wfile.write(body if isinstance(body, bytes) else json.dumps(body).encode())

    def do_GET(self):
        if self.path == "/":
            self.send((HERE / "index.html").read_bytes(), "text/html")
        elif self.path == "/api/state":
            with LOCK:
                body = state()
            self.send(body)
        else:
            self.send({}, code=404)

    def do_POST(self):
        try:
            if self.headers.get("Content-Type") != "application/json":
                raise ValueError("bad request")
            b = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 20000)))
            if self.path == "/api/run":
                start(next(o for o in orders() if o["id"] == b["id"]))
            elif self.path == "/api/order":
                title, text = str(b["title"]).strip()[:80], str(b["text"]).strip()[:2000]
                if not title or not text:
                    raise ValueError("Give the order a name and a description.")
                with LOCK:
                    known = orders()
                    known.append({"id": f"order-{len(known) + 1:03}", "title": title, "text": text})
                    (HERE / "orders.json").write_text(json.dumps(known, indent=1))
                if not LINE.locked():
                    start(known[-1])
            else:
                return self.send({}, code=404)
        except ValueError as e:
            return self.send({"error": str(e)}, code=400)
        except (StopIteration, KeyError, TypeError):
            return self.send({"error": "bad request"}, code=400)
        with LOCK:
            body = state()
        self.send(body)

    def log_message(self, *_):
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8091
    print(f"Brixero Plant: http://127.0.0.1:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
