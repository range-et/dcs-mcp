def _bios_control_tools(control: BiosControl) -> list[Tool]:
    tools: list[Tool] = []
    label = control.description
    category = f"{control.category}; {control.identifier}; {control.control_type}"
    for spec in control.inputs:
        if spec.interface in ("set_state", "variable_step") and spec.max_value is not None:
            minimum = -spec.max_value if spec.interface == "variable_step" else 0
            values = json.dumps({"type": "integer", "minimum": minimum, "maximum": spec.max_value})
            tools.append(Tool("bios", control.identifier, spec.interface, label, category, values))
            if spec.interface == "set_state" and spec.max_value == 1:
                tools.append(
                    Tool("bios", control.identifier, "press", f"Press {label}", category, fixed=1)
                )
        elif spec.interface == "fixed_step":
            for direction, value in (("Increase", "INC"), ("Decrease", "DEC")):
                tools.append(
                    Tool(
                        "bios",
                        control.identifier,
                        spec.interface,
                        f"{direction} {label}",
                        category,
                        fixed=value,
                    )
                )
        elif spec.interface == "action" and spec.argument:
            tools.append(
                Tool(
                    "bios",
                    control.identifier,
                    spec.interface,
                    f"{spec.argument} {label}",
                    category,
                    fixed=spec.argument,
                )
            )
        elif spec.interface == "set_string":
            schema = json.dumps(
                {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 128,
                    "pattern": r"^[ -~]{1,128}(?![\s\S])",
                }
            )
            tools.append(
                Tool("bios", control.identifier, spec.interface, f"Enter text in {label}", category, schema)
            )
        else:
            tools.append(
                Tool(
                    "bios",
                    control.identifier,
                    spec.interface,
                    label,
                    category,
                    unavailable="Installed interface has no supported argument schema",
                )
            )
    return tools
