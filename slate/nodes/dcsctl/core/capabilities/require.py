def require(capability_id: str, platform: str) -> Capability:
    """Return the capability, or raise if this platform or build cannot provide it."""
    capability = _BY_ID[capability_id]
    if ANY_PLATFORM not in capability.platforms and platform not in capability.platforms:
        raise UnsupportedPlatformError(
            f"{capability_id} requires {', '.join(capability.platforms)}; this is {platform}."
        )
    if capability.status is CapabilityStatus.NOT_IMPLEMENTED:
        raise NotImplementedCapabilityError(
            f"{capability_id} is not implemented yet (roadmap phase {capability.phase})."
        )
    return capability
