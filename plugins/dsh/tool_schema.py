"""Remove generated display hints without changing accepted inputs or results."""


def compact(schema):
    if not schema:
        return schema
    result = dict(schema)
    result.pop("title", None)
    if "properties" in result:
        result["properties"] = {
            name: compact(field) for name, field in result["properties"].items()
        }
    if "items" in result:
        result["items"] = compact(result["items"])
    if result.get("additionalProperties") is True:
        result.pop("additionalProperties")
    if result.get("default") in (None, ""):
        result.pop("default", None)
    return result
