"""Example skill: a pure function wrapped as a pluggable capability."""


def run(kernel, text=""):
    return {"words": len(text.split()), "chars": len(text)}
