"""Example skill: proves a dropped-in folder can use the kernel's memory."""


def run(kernel, message="hello"):
    kernel.memory.put("skills", "echo_skill.last_message", message)
    return f"echo: {message}"
