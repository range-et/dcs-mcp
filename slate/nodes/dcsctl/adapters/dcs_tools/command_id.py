def command_id(tool: catalog_tools.Tool) -> str:
    key = (tool.source, tool.identifier, tool.interface, tool.label, tool.fixed, tool.value_schema)
    return hashlib.sha256(json.dumps(key).encode()).hexdigest()[:20]
