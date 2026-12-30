"""How long connections to the vendors people wait on are kept open while idle."""

KEEP_CONNECTIONS_S = 300.0
"""The HTTP clients' default is 5 s, so nearly every spoken question began by opening new
connections to the models, several round trips each. One the vendor closes sooner is replaced."""
