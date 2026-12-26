"""Explicit opt-in JSON inference. Never load credentials here."""

from contextlib import closing
from http.client import HTTPSConnection, HTTPException
import json
from .core import Invalid
from .local_model import unique


class RemoteModel:
    @property
    def connection(self):
        return HTTPSConnection

    def __init__(self, model, key):
        self.model = model
        self.key = key

    def structured(self, instruction, context, schema):
        body = dict(
            model=self.model,
            store=False,
            max_output_tokens=2048,
            instructions=instruction,
            input=json.dumps(context, ensure_ascii=False),
            text={
                "format": {
                    "type": "json_schema",
                    "name": "destination",
                    "strict": True,
                    "schema": schema,
                }
            },
        )
        try:
            with closing(self.connection("api.openai.com", timeout=20)) as conn:
                conn.request(
                    "POST",
                    "/v1/responses",
                    json.dumps(body).encode(),
                    {"Content-Type": "application/json", "Authorization": "Bearer " + self.key},
                )
                response = conn.getresponse()
                if response.status in (401, 403):
                    raise Invalid("モデルの認証または利用権限を確認してください。")
                if response.status == 429:
                    raise Invalid("モデルの利用制限に達しました。自動再送はしません。")
                if response.status != 200:
                    raise ValueError
                raw = response.read(131073)
                if len(raw) > 131072:
                    raise ValueError
            result = json.loads(raw, object_pairs_hook=unique)
            if result["status"] != "completed":
                raise ValueError
            (message,) = [item for item in result["output"] if item["type"] != "reasoning"]
            (part,) = message["content"]
            if part["type"] == "refusal":
                raise Invalid("モデルが依頼を辞退しました。手動で指定してください。")
            if message["type"] != "message" or part["type"] != "output_text":
                raise ValueError
            return json.loads(part["text"], object_pairs_hook=unique)
        except Invalid:
            raise
        except TimeoutError:
            raise Invalid("モデルの応答がタイムアウトしました。案は未変更です。") from None
        except (ValueError, KeyError, TypeError, RecursionError, OSError, HTTPException):
            raise Invalid("モデルの応答を確認できません。案は変更していません。") from None
