"""A small stand-in for a Hikvision door terminal and number plate camera, for the tests."""
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Fake:
    def __init__(self, user="admin", password="secret-1"):
        self.people, self.cards, self.events, self.plates, self.opened = {}, {}, [], [], []
        self.calls, self.fail, self.refused = [], False, 0
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self, code, body=b"", headers=()):
                self.send_response(code)
                for k, v in headers:
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def handle_any(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                auth = self.headers.get("Authorization", "")
                if not auth.startswith("Digest"):
                    return self.answer(401, headers=[("WWW-Authenticate", 'Digest realm="hik", nonce="abc", qop="auth"')])
                import hashlib
                g = lambda k: (re.search(k + r'="?([^",]+)', auth) or [0, ""])[1]
                md = lambda t: hashlib.md5(t.encode()).hexdigest()
                good = md(f'{md(f"{user}:hik:{password}")}:abc:{g("nc")}:{g("cnonce")}:auth:{md(self.command + ":" + self.path)}')
                if g("response") != good:
                    fake.refused += 1
                    return self.answer(401, headers=[("WWW-Authenticate", 'Digest realm="hik", nonce="abc", qop="auth"')])
                if fake.fail:
                    return self.answer(500, b"busy")
                fake.calls.append((self.command, self.path.split("?")[0]))
                self.answer(200, fake.reply(self.path.split("?")[0], raw))

            do_GET = do_POST = do_PUT = handle_any

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.host = f"127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def reply(self, path, raw):
        if path.endswith("UserInfo/SetUp"):
            u = json.loads(raw)["UserInfo"]
            self.people[u["employeeNo"]] = u
        elif path.endswith("CardInfo/SetUp"):
            c = json.loads(raw)["CardInfo"]
            assert len(c["cardNo"]) <= 20
            self.cards[c["cardNo"]] = c["employeeNo"]
        elif path.endswith("UserInfo/Delete"):
            for x in json.loads(raw)["UserInfoDelCond"]["EmployeeNoList"]:
                self.people.pop(x["employeeNo"], None)
                self.cards = {k: v for k, v in self.cards.items() if v != x["employeeNo"]}
        elif path.endswith("AcsEvent"):
            q = json.loads(raw)["AcsEventCond"]
            assert q["maxResults"] <= 10 and len(q["searchID"]) <= 20
            rows = [e for e in self.events if e["time"] >= q["startTime"]]
            part = rows[q["searchResultPosition"]:][:10]
            more = q["searchResultPosition"] + len(part) < len(rows)
            return json.dumps({"AcsEvent": {"responseStatusStrg": "MORE" if more else "OK", "InfoList": part}}).encode()
        elif path.endswith("vehicleDetect/plates"):
            after = re.search(rb"<picTime>(.*)</picTime>", raw)[1].decode()
            rows = "".join(f"<Plate><captureTime>{t}</captureTime><plateNumber>{p}</plateNumber><picName>{n}</picName></Plate>"
                           for n, t, p in self.plates if n > after)
            return f'<Plates xmlns="http://www.hikvision.com/ver20/XMLSchema">{rows}</Plates>'.encode()
        else:
            self.opened.append(path)
        return b'{"statusCode": 1}'
