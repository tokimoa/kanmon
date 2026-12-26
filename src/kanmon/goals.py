"""Shared structured goal extraction. Values here convey no authority."""

from .core import Invalid
from .local_model import LocalModel
import json


def extract_goal(model, instruction, context, fields):
    schema = {
        "type": "object",
        "properties": {k: {"type": v} for k, v in fields.items()},
        "required": list(fields),
        "additionalProperties": False,
    }
    try:
        if isinstance(model, LocalModel):
            out = model.generate_json(
                instruction + " Return only JSON matching " + json.dumps(schema), context
            )
        else:
            out = model.structured(instruction, context, schema)
    except Invalid:
        raise
    except Exception:
        raise Invalid("モデルから応答を取得できませんでした。") from None
    types = {"integer": int, "boolean": bool, "string": str}
    if (
        not isinstance(out, dict)
        or out.keys() != fields.keys()
        or any(type(out[k]) is not types[t] for k, t in fields.items())
    ):
        raise Invalid("目的の形式が不正です。")
    return out
