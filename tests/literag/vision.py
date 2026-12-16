"""Synthetic vision wire fixture. No model, account or outside connection."""
import base64
import io
import json
import os

from fastapi import FastAPI, Request, Response
from PIL import Image


def vision_server():
    app = FastAPI()
    app.state.requests = []
    app.state.fail = False

    @app.post("/chat/completions")
    async def inspect(request: Request):
        data = await request.json()
        app.state.requests.append(data)
        parts = data["messages"][-1]["content"]
        colors = []
        for block in parts[1:]:
            raw = base64.b64decode(block["image_url"]["url"].split(",")[1], validate=True)
            with Image.open(io.BytesIO(raw)) as im:
                red, _, blue = im.convert("RGB").getpixel((5, 5))
                colors.append("红色" if red > blue else "蓝色")
        if app.state.fail:
            return Response("private error", status_code=503)
        delta = {"content": "图片颜色为" + "、".join(colors)}
        item = {"choices": [{"delta": delta, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 433, "completion_tokens": 8, "total_tokens": 441}}
        return Response("data: " + json.dumps(item) + "\n\ndata: [DONE]\n\n", media_type="text/event-stream")
    return app


def install_fixture(url, tenant, user):
    from app.core.identity import Principal
    from app.model_gateway.registry import publish_model, save_model_compatibility_report, select_user_model

    key = "dk-vision-fixture"
    publish_model(key, "合成视觉接口", "openai-compatible", "synthetic-vision", url, {
        "native_multimodal": True, "streaming": True, "tool_calls": True, "deployment_context_tokens": 8192,
    }, "test")
    save_model_compatibility_report(key, {"status": "passed", "checks": [
        {"name": "native_multimodal", "status": "passed", "probe": "paired_colors_v1"}]})
    select_user_model(key, Principal(tenant, user))
    os.environ["FAB_CHAT_VISION_DEPLOYMENTS"] = json.dumps([{
        "model_id": key, "provider_model": "synthetic-vision", "api_format": "openai_chat",
        "base_url": url, "max_image_tokens": 1024}])
