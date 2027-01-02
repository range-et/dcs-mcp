def is_halo_visible(inputs: HelmetUiInputs) -> bool:
    return (
        inputs.enabled
        and inputs.sim_foreground
        and inputs.in_simulation
        and inputs.in_cockpit
        and not inputs.menu_open
    )
