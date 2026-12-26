def parse_dcs_flight_state(status: dict[str, str], cockpit_notes: tuple[str, ...] = ()) -> FlightContext:
    nums: dict[str, float] = {}
    for k in ('flight.ias_mps', 'flight.altitude_agl_m', 'flight.self.Heading', 'flight.mechanical.gear.value', 'flight.mechanical.speedbrakes.value', 'flight.mechanical.flaps.value', 'flight.aoa_raw', 'flight.aoa_rad', 'flight.vertical_speed_mps', 'flight.mach', 'flight.accel.y', 'flight.engine.RPM.left', 'flight.engine.RPM.right', 'flight.engine.fuel_internal', 'flight.engine.Temperature.left', 'flight.payload.gun_rounds', 'flight.payload.missiles', 'flight.snares.chaff', 'flight.snares.flare'):
        raw = status.get(k, '')
        if raw:
            with contextlib.suppress(ValueError):
                v = float(raw)
                if math.isfinite(v):
                    nums[k] = v
    ias_kt = nums['flight.ias_mps'] * 1.943844 if 'flight.ias_mps' in nums else None
    agl_ft = nums['flight.altitude_agl_m'] * 3.28084 if 'flight.altitude_agl_m' in nums else None
    hdg = (nums['flight.self.Heading'] * 57.2957795) % 360.0 if 'flight.self.Heading' in nums else None
    aoa_deg = nums['flight.aoa_rad'] * 57.2957795 if 'flight.aoa_rad' in nums else nums.get('flight.aoa_raw')
    vsi_fpm = nums['flight.vertical_speed_mps'] * 196.8504 if 'flight.vertical_speed_mps' in nums else None
    rpm_l = nums.get('flight.engine.RPM.left')
    rpm_r = nums.get('flight.engine.RPM.right')
    rpm_pct = max(rpm_l, rpm_r) if rpm_l is not None and rpm_r is not None else (rpm_l if rpm_l is not None else rpm_r)
    raw_temp = nums.get('flight.engine.Temperature.left')
    coolant_temp_c = raw_temp if raw_temp is not None and raw_temp > 0 else None
    gear_down = None if 'flight.mechanical.gear.value' not in nums else nums['flight.mechanical.gear.value'] > 0.5
    sb_out = None if 'flight.mechanical.speedbrakes.value' not in nums else nums['flight.mechanical.speedbrakes.value'] > 0.1
    flaps_down = None if 'flight.mechanical.flaps.value' not in nums else nums['flight.mechanical.flaps.value'] > 0.1
    if gear_down is True:
        airborne = (ias_kt is not None and ias_kt >= 85.0) or (agl_ft is not None and agl_ft >= 120.0)
    else:
        airborne = (agl_ft is not None and agl_ft >= 15.0) or (ias_kt is not None and ias_kt >= 70.0 and gear_down is False)
    return FlightContext(
        sim='dcs',
        aircraft=status.get('aircraft', ''),
        session=status.get('session', ''),
        airborne=airborne,
        paused=status.get('paused') == 'true',
        multiplayer=status.get('multiplayer') == 'true',
        ias_kt=ias_kt,
        altitude_agl_ft=agl_ft,
        heading_deg=hdg,
        gear_down=gear_down,
        speedbrake_out=sb_out,
        flaps_down=flaps_down,
        aoa_deg=aoa_deg,
        vertical_speed_fpm=vsi_fpm,
        mach=nums.get('flight.mach'),
        g_load=nums.get('flight.accel.y'),
        rpm_pct=rpm_pct,
        fuel_internal=nums.get('flight.engine.fuel_internal'),
        coolant_temp_c=coolant_temp_c,
        gun_rounds=int(nums['flight.payload.gun_rounds']) if 'flight.payload.gun_rounds' in nums else None,
        missiles=int(nums['flight.payload.missiles']) if 'flight.payload.missiles' in nums else None,
        stores=status.get('flight.payload.stores', ''),
        chaff=int(nums['flight.snares.chaff']) if 'flight.snares.chaff' in nums else None,
        flare=int(nums['flight.snares.flare']) if 'flight.snares.flare' in nums else None,
        cockpit_notes=cockpit_notes
    )
