"""Bootstrap for the dedicated MLX Python environment.

Source travels with the frozen app. It runs with -I, so neither a downloaded model
nor the working directory can supply Python imports. The server contract is pinned
to packages.MLX_VERSION. Never expose the stock server's arbitrary model loader.
"""

SOURCE = r"""
import hmac
import json
import os
import sys
from argparse import Namespace
from functools import partial
from http.server import ThreadingHTTPServer
from mlx_lm.server import APIHandler, LRUPromptCache, ModelProvider, ResponseGenerator

path, alias, port, chat_route, options = sys.argv[1:]
token = os.environ.pop("MOSAEL_MLX_KEY")
with open(os.path.join(path, "config.json"), encoding="utf-8") as source:
    metadata = json.load(source)
context = metadata.get("text_config", metadata).get("max_position_embeddings")


class LocalModel(ModelProvider):
    def load(self, model_path, adapter_path=None, draft_model_path=None):
        if model_path not in (alias, "default_model") or adapter_path is not None:
            raise ValueError("Only the selected model is available.")
        if draft_model_path not in (None, "default_model"):
            raise ValueError("Draft models are disabled.")
        return super().load("default_model", None, "default_model")


class LocalServer(ThreadingHTTPServer):
    def service_actions(self):
        # mlx-lm catches model-loading failures on its generation thread.
        # An HTTP listener with no generator can never serve another chat.
        if not generator.is_healthy:
            raise SystemExit(1)


class LocalAPI(APIHandler):
    def authorized(self):
        if not hmac.compare_digest(self.headers.get("Authorization", "").encode(), ("Bearer " + token).encode()):
            self.send_error(401)
            return False
        return True

    def do_GET(self):
        if not self.authorized():
            return
        if self.path != "/v1/models":
            self.send_error(404)
            return
        ready = self.response_generator.is_healthy and self.response_generator.model_provider.model is not None
        self._set_completion_headers(200 if ready else 503)
        self.end_headers()
        model = {"object":"model","id":alias,"meta":{"n_ctx":context}}
        self.wfile.write(json.dumps({"object":"list","data":[model]}).encode())

    def do_POST(self):
        if not self.authorized():
            return
        if self.path != chat_route:
            self.send_error(404)
            return
        size = self.headers.get("Content-Length", "")
        if not size.isdigit() or len(size) > 8 or not 0 < int(size) <= 8 * 1024 * 1024:
            self.send_error(413)
            return
        super().do_POST()


config = Namespace(
    model=path, pipeline=False, adapter_path=None, draft_model=None,
    trust_remote_code=False, chat_template="", use_default_chat_template=False, chat_template_args=json.loads(options),
    allowed_origins=[], num_draft_tokens=0, temp=0.0, top_p=1.0, top_k=0, min_p=0.0,
    max_tokens=2048, prompt_cache_bytes=256 * 1024**2, decode_concurrency=1, prompt_concurrency=1,
    prefill_step_size=512, kv_bits=None, kv_group_size=64, quantized_kv_start=0,
)
generator = ResponseGenerator(LocalModel(config), LRUPromptCache(2))
with LocalServer(("127.0.0.1", int(port)), partial(LocalAPI, generator)) as server:
    server.serve_forever()
"""
