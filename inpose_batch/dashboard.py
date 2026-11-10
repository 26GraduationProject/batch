"""Loopback-only, read-only UI over preloaded offline artifacts."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from dataclasses import replace
from urllib.parse import parse_qs, urlparse

from .common import ContractError, encode_json, integer, require
from .profiles import ProfileRecommender
from .feed_selector import FeedSelector
from .media import load_media


def make_server(snapshot, context, context_sha, port=8765, media_path=None):
    integer(port, "port")
    require(port <= 65535, "invalid port")
    recommender = ProfileRecommender(snapshot, context)
    images, media_sha = load_media(media_path, snapshot, context)
    web = Path(__file__).with_name("web")
    assets = {"/": ("text/html; charset=utf-8", (web / "index.html").read_bytes()),
              "/app.js": ("text/javascript; charset=utf-8", (web / "app.js").read_bytes()),
              "/style.css": ("text/css; charset=utf-8", (web / "style.css").read_bytes())}
    viewers = {v["userId"] for v in snapshot.viewers}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, status, content, mime="application/json; charset=utf-8"):
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(content)

        def do_GET(self):
            # Do not allow arbitrary Host headers / DNS rebinding to a local data viewer.
            if self.headers.get("Host") not in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}:
                self.send(403, encode_json({"error": "loopback Host required"}))
                return
            path = urlparse(self.path)
            try:
                if path.path in assets:
                    mime, raw = assets[path.path]
                    self.send(200, raw, mime)
                    return
                if path.path in images:
                    mime, raw = images[path.path]
                    self.send(200, raw, mime)
                    return
                if path.path == "/api/meta":
                    result = {"snapshot": snapshot.summary(), "profileContextSha256": context_sha,
                              "users": [{"userId": uid, "type": u["type"], "preferenceStatus": recommender.preferences[uid]["status"],
                                         "portfolioCount": recommender.h[uid]["sourceCount"]}
                                        for uid, u in recommender.users.items() if uid in viewers and u["eligible"]],
                              "dataMode": snapshot.manifest["kind"], "databaseAccess": False,
                              "mediaImageCount": len(images), "mediaSha256": media_sha}
                elif path.path == "/api/recommend":
                    query = parse_qs(path.query)
                    uid = query.get("viewerId", [""])[0]
                    limit = int(query.get("limit", ["12"])[0])
                    result = recommender.recommend(uid, limit)
                    result["profileContextSha256"] = context_sha
                    result["mediaSha256"] = media_sha
                    result["mediaImageCount"] = len(images)
                    for key in ("forward", "reciprocal"):
                        for item in result[key]:
                            avatar = f'/media/profile/{item["targetId"]}'
                            photo = f'/media/feed/{item["representativeFeedId"]}'
                            item["profileImageUrl"] = avatar if avatar in images else None
                            item["portfolioImageUrl"] = photo if photo in images else None
                    viewer = recommender.users[uid]
                    def visible_owner(owner):
                        candidate = recommender.users.get(owner)
                        return bool(candidate and candidate["eligible"]
                                    and owner not in viewer["excludedUserIds"]
                                    and uid not in candidate["excludedUserIds"]
                                    and uid not in recommender.viewer_exclusions.get(owner, set())
                                    and (viewer["languageId"] is None or viewer["languageId"] == candidate["languageId"]))
                    effective = replace(snapshot, feeds=[{**f, "eligible": f["eligible"] and visible_owner(f["ownerUserId"])}
                                                         for f in snapshot.feeds])
                    result["feeds"] = FeedSelector().select(effective, recommender.preferences[uid], limit)
                    result["feeds"]["eligibilityPolicy"] = "profile-context-filtered-feed-v1"
                    for item in result["feeds"]["items"]:
                        url = f'/media/feed/{item["targetId"]}'
                        item["imageUrl"] = url if url in images else None
                else:
                    self.send(404, encode_json({"error": "not found"}))
                    return
                self.send(200, encode_json(result))
            except (ContractError, ValueError) as exc:
                self.send(400, encode_json({"error": str(exc)}))

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(snapshot, context, context_sha, port=8765, media_path=None):
    server = make_server(snapshot, context, context_sha, port, media_path)
    print(f"Inpose offline dashboard: http://127.0.0.1:{server.server_port} ({snapshot.manifest['kind']}; no DB access)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
