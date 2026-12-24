def proposal(self, arguments: Any) -> CatalogAction:
    if isinstance(arguments, str):
        arguments = json.loads(arguments)
    if not isinstance(arguments, dict):
        raise ValueError("Tool arguments must be an object")
    expected = {"value"} if self.value_schema else set()
    if set(arguments) != expected or self.unavailable:
        raise ValueError("Unknown arguments or unavailable tool")
    value = arguments.get("value", self.fixed)
    if self.value_schema:
        spec = json.loads(self.value_schema)
        kind = spec["type"]
        if kind == "integer" and type(value) is not int:
            raise ValueError("Integer value required")
        if kind == "number" and (
            not isinstance(value, (float, int))
            or isinstance(value, bool)
            or not math.isfinite(value)
        ):
            raise ValueError("Finite numeric value required")
        if kind in ("number", "integer") and not spec["minimum"] <= value <= spec["maximum"]:
            raise ValueError("Value outside installed limits")
        if kind == "string" and (
            not isinstance(value, str) or not re.fullmatch(r"[ -~]{1,128}", value)
        ):
            raise ValueError("Single-line text required")
    return CatalogAction(
        source=self.source,
        identifier=self.identifier,
        interface=self.interface,
        value=value,
        label=self.label,
    )
