def call(self, name: str, arguments: dict[str, Any]) -> Any:
    if name not in TOOLS:
        raise InvalidInputError('Unknown mission tool.')
    args = TOOLS[name][0].model_validate(arguments)
    if self.stop.is_set() and name != 'mission_stop':
        raise InterruptedError('Mission request cancelled.')
    if isinstance(args, contracts.MissionStart):
        return self.start(args.mission) if name == 'mission_start' else mission_catalog.briefing(Path(args.mission))
    if isinstance(args, contracts.MissionPause):
        return self.pause(args.paused)
    if isinstance(args, contracts.CommandSearch):
        return dcs_tools.list_commands(self.profile, args.query, args.offset)
    if isinstance(args, contracts.WorkflowLookup):
        return dcs_tools.get_workflow(self.profile, args.workflow, args.aircraft) if args.workflow.strip() else dcs_tools.list_workflows(self.profile, args.aircraft)
    if isinstance(args, contracts.MissionCommand):
        return dcs_tools.execute(self.store.settings(), args.command_id, args.value, args.aircraft, args.session, self.stop)
    if isinstance(args, contracts.MissionWait):
        if self.stop.wait(args.seconds):
            raise InterruptedError('Wait cancelled.')
        return self.observe()
    if isinstance(args, contracts.FlightStep):
        result = flight_step.execute(self.store.settings(), args, self.stop)
        result['observation'] = self._route(result['observation'])
        return result
    if isinstance(args, contracts.MissionFinish):
        return {**args.model_dump(), 'verification': 'agent_claim_only'}
    if name == 'mission_stop':
        return self.close()
    return self.observe()
