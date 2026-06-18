#!/usr/bin/env python3
"""Serve the SkyOwl Strands browser voice client (AWS strands-ws sample pattern)."""

import argparse
import json
import os
import secrets
import string
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse


class SkyOwlClientHandler(BaseHTTPRequestHandler):
    websocket_url: str | None = None
    session_id: str | None = None

    def log_message(self, format, *args):
        sys.stderr.write(f"[{self.log_date_time_string()}] {format % args}\n")

    def do_GET(self):
        parsed_path = urlparse(self.path)
        if parsed_path.path in ("/", "/index.html"):
            self._serve_client_page()
        elif parsed_path.path == "/api/connection":
            self._serve_connection_info()
        elif parsed_path.path == "/api/profiles":
            self._serve_profiles()
        else:
            self.send_error(404, "File not found")

    def _serve_client_page(self):
        try:
            html_path = os.path.join(os.path.dirname(__file__), "strands-client.html")
            with open(html_path, encoding="utf-8") as f:
                html_content = f.read()

            if self.websocket_url:
                html_content = html_content.replace(
                    'id="presignedUrl" placeholder="ws://localhost:8080/ws"',
                    f'id="presignedUrl" placeholder="ws://localhost:8080/ws" value="{self.websocket_url}"',
                )

            body = html_content.encode()
            self.send_response(200)
            self.send_header("Content-type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except FileNotFoundError:
            self.send_error(404, "strands-client.html not found")

    def _serve_connection_info(self):
        response = {
            "websocket_url": self.websocket_url or "",
            "session_id": self.session_id,
            "status": "ok" if self.websocket_url else "no_connection",
        }
        body = json.dumps(response, indent=2).encode()
        self.send_response(200)
        self.send_header("Content-type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_profiles(self):
        profiles_path = os.path.join(os.path.dirname(__file__), "profiles.json")
        try:
            with open(profiles_path, encoding="utf-8") as f:
                content = f.read().encode()
        except FileNotFoundError:
            content = b"[]"
        self.send_response(200)
        self.send_header("Content-type", "application/json")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


def main() -> int:
    parser = argparse.ArgumentParser(description="SkyOwl Strands browser voice client")
    parser.add_argument(
        "--ws-url",
        default=os.getenv("WS_URL", "ws://localhost:8080/ws"),
        help="WebSocket server URL (default: ws://localhost:8080/ws)",
    )
    parser.add_argument("--port", type=int, default=8000, help="Web server port (default: 8000)")
    parser.add_argument("--no-browser", action="store_true", help="Do not open browser automatically")
    args = parser.parse_args()

    session_id = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(50))
    SkyOwlClientHandler.websocket_url = args.ws_url
    SkyOwlClientHandler.session_id = session_id

    httpd = HTTPServer(("", args.port), SkyOwlClientHandler)
    server_url = f"http://localhost:{args.port}"

    print("=" * 60)
    print("SkyOwl Strands Browser Client")
    print("=" * 60)
    print(f"Web UI:  {server_url}")
    print(f"WS URL:  {args.ws_url}")
    print("Press Ctrl+C to stop")
    print("=" * 60)

    if not args.no_browser:
        webbrowser.open(server_url)

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
    return 0


if __name__ == "__main__":
    sys.exit(main())