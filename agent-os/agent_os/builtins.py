"""Built-in tools used by the demo and tests. All $0, local, stdlib only."""
from __future__ import annotations

from .kernel import Kernel
from .tools import Tool


def register_builtins(kernel: Kernel) -> None:
    def add(a: float, b: float):
        return a + b

    def remember(namespace: str, key: str, value: str):
        kernel.memory.put(namespace, key, value)
        return f"remembered {namespace}/{key}"

    def recall(namespace: str, key: str):
        return kernel.memory.get(namespace, key)

    def paid_report(title: str):
        # Stand-in for any tool that costs money (API credits, ads, purchases).
        return f"report '{title}' generated"

    def public_post(text: str):
        # Stand-in for posting in someone's name — never autopilot.
        return f"posted: {text}"

    kernel.tools.register(Tool("add", add, "Add two numbers"))
    kernel.tools.register(Tool("remember", remember, "Write to persistent memory"))
    kernel.tools.register(Tool("recall", recall, "Read from persistent memory"))
    kernel.tools.register(Tool("paid_report", paid_report,
                               "Costs money to run", cost_usd=12.00))
    kernel.tools.register(Tool("public_post", public_post,
                               "Publishes publicly", public=True))
