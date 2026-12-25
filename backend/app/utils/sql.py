def like_pattern(term: str) -> str:
    """Build a substring LIKE pattern in which ``%`` and ``_`` are literal.
    Pass a backslash as the ``escape`` argument of ``ilike``."""
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"
