class Phase(StrEnum):
    NOT_STARTED = "not_started"
    STARTING = "starting"  # process logged its command line; GUI not ready yet
    LAUNCHER = "launcher"  # started without --no-launcher; the built-in launcher shows first
    MENU = "menu"  # GUI hooks loaded, no mission
    LOADING = "loading"  # loadMission seen, control not yet passed to the player
    IN_MISSION = "in_mission"  # "Control passed to the player"
    EXITED = "exited"  # "=== Log closed."
