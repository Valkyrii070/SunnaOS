"""State shared with Code sections that still live in the window."""


def workspace_field(name):
    """Keep a single owner while old callers still assign to Code attributes."""
    def read(code):
        return getattr(code._workspace, name)

    def write(code, value):
        setattr(code._workspace, name, value)

    return property(read, write)
