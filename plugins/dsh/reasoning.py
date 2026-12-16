"""One reasoning setting across DSH routes. Never infer support from model names."""

EFFORT = "max"


class UnsupportedEffort(ValueError):
    pass


def require_catalog(spec):
    routes = spec.get("reasoningEfforts")
    if not isinstance(routes, dict) or routes.get(EFFORT) != EFFORT:
        raise UnsupportedEffort("Octopus route does not map max to max")
