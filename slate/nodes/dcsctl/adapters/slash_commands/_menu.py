def _menu(prompt: Prompt) -> str:
    rows = []
    for index, tool in enumerate(prompt.tools, 1):
        reason = dcs_tools.describe(tool)["unavailable"]
        suffix = f" [unavailable: {reason}]" if reason else ""
        rows.append(f"{index}. {tool.label} ({tool.interface}){suffix}")
    return (
        f"{prompt.aircraft} — choose a number or option:\n"
        + "\n".join(rows)
        + ("\n/cancel to cancel. Refine with /<control words> if more choices are needed.")
    )
