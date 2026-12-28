"""Fictional API. No network or actual waiting."""
def next_attempt(elapsed, delay):
    return max(0, delay - elapsed)
