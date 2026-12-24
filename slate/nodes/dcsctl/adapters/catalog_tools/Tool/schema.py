def schema(self) -> dict[str, Any]:
    properties = {"value": json.loads(self.value_schema)} if self.value_schema else {}
    return {
        "name": self.name,
        "description": f"{self.label}. {self.category}.",
        "parameters": {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        },
    }
