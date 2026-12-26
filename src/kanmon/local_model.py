"""Local JSON generation shared by the optional demo adapters."""

import json
from .core import Invalid


def unique(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError
    return result


class LocalModel:
    """Explicitly loaded local weights. No downloads or remote tokenizer code."""

    hybrid = True

    def __init__(self, path):
        import os

        os.environ["HF_HUB_OFFLINE"] = "1"
        if not path.is_dir():
            raise Invalid("モデルのディレクトリを確認してください。")
        from mlx_lm import load  # type: ignore[import-not-found]

        self.name = path.name
        if path.parent.name == "snapshots":
            self.name = path.parent.parent.name.split("--")[-1] + "@" + path.name[:10]
        self.model, self.tok = load(
            str(path.resolve()), tokenizer_config={"trust_remote_code": False}
        )

    def generate_json(self, instruction, context):
        from mlx_lm import generate  # type: ignore[import-not-found]
        from mlx_lm.sample_utils import make_sampler  # type: ignore[import-not-found]

        messages = [
            dict(
                role="system",
                content=instruction,
            ),
            dict(role="user", content=json.dumps(context, ensure_ascii=False)),
        ]
        prompt = self.tok.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True, enable_thinking=False
        )
        output = generate(
            self.model,
            self.tok,
            prompt=prompt,
            sampler=make_sampler(temp=0),
            max_tokens=192,
            verbose=False,
        )
        if "gpt-oss" in self.name.lower():
            marker = "<|channel|>final<|message|>"
            if marker in output:
                output = output.split(marker)[-1].removesuffix("<|return|>")
        try:
            return json.loads(output, object_pairs_hook=unique)
        except ValueError:
            raise Invalid("モデルの応答が単一の JSON ではありません。") from None
