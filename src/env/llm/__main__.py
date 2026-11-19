"""First-run check of the lab key: `python -m env.llm` makes one tiny live call and prints the result.

Never prints the key. Exit code 0 = the environment can talk to the LLM.
"""

import sys

from pydantic import BaseModel

from .client import LLMClient, Prompt
from .config import LLMConfig
from .transport import LLMError, Transport


class Pong(BaseModel):
    ok: bool


PING = Prompt(name="ping", version=1, system="Reply with JSON only.", user='Reply with {{"ok": true}}.')


def main(config: LLMConfig | None = None, transport: Transport | None = None) -> int:
    config = config or LLMConfig.from_env()
    config.mode = "live"  # a ping must really reach the provider
    try:
        r = LLMClient(config, transport).call("ping", PING, {}, Pong, phase="setup")
    except LLMError as e:
        print(f"✗ {e}")
        return 1
    print(f"✓ {config.model} answered ok={r.value.ok} ({r.prompt_tokens}+{r.completion_tokens} tokens)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
