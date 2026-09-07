"""Shared fixtures: a throwaway HTTP server that records what the SDK sends."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest


class _Recorder(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)

        self.server.received.append({
            "path": self.path,
            "authorization": self.headers.get("Authorization"),
            "body": json.loads(body or b"{}"),
        })

        status = self.server.respond_with
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok": true}')

    def log_message(self, *args):
        pass  # keep pytest output clean


@pytest.fixture
def collector():
    """A local server that captures every trace the SDK delivers."""
    server = HTTPServer(("127.0.0.1", 0), _Recorder)
    server.received = []
    server.respond_with = 200

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    host, port = server.server_address
    server.url = f"http://{host}:{port}"

    yield server

    server.shutdown()
    server.server_close()


class FakeMessage:
    def __init__(self, content):
        self.content = content


class FakeChoice:
    def __init__(self, content):
        self.message = FakeMessage(content)


class FakeUsage:
    def __init__(self, prompt_tokens=0, completion_tokens=0):
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens


class FakeOpenAIResponse:
    """Shaped like an OpenAI / Groq chat completion."""

    def __init__(self, content="hello", prompt_tokens=100, completion_tokens=50):
        self.choices = [FakeChoice(content)]
        self.usage = FakeUsage(prompt_tokens, completion_tokens)


class FakeAnthropicBlock:
    def __init__(self, text):
        self.text = text
        self.type = "text"


class FakeAnthropicUsage:
    def __init__(self, input_tokens=0, output_tokens=0):
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens


class FakeAnthropicResponse:
    """Shaped like an Anthropic message."""

    def __init__(self, text="hi", input_tokens=100, output_tokens=50):
        self.content = [FakeAnthropicBlock(text)]
        self.usage = FakeAnthropicUsage(input_tokens, output_tokens)
