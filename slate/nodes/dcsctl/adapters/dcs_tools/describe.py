def describe(tool: catalog_tools.Tool, bindings: tuple[str, ...] = ()) -> dict[str, Any]:
    return {
        'id': command_id(tool),
        'label': tool.label,
        'category': tool.category,
        'source': tool.source,
        'interface': tool.interface,
        'arguments': tool.schema()['parameters'],
        'bindings': list(bindings),
        'unavailable': '' if gear_state(tool) else tool.unavailable
    }
