"""Runtime-only timing for the five monitored FIXED signals."""

GREEN_SECONDS = {"411926415": 24, "5778300421": 25, "411926497": 25,
                 "411925926": 25, "411918581": 25}


def configure_fixed_cycle(tls, signals):
    for signal in signals:
        key = signal.tls_id
        if key not in GREEN_SECONDS:
            continue
        current = tls.getProgram(key)
        logic = next(p for p in tls.getAllProgramLogics(key) if p.programID == current)
        green = GREEN_SECONDS[key]
        phases = logic.phases
        if (len(phases) != 4 or any("G" not in phases[i].state for i in (0, 2))
                or any("y" not in phases[i].state or phases[i].duration != 30 - green
                       for i in (1, 3))):
            raise ValueError(f"Unexpected FIXED phase plan for {key}")
        for i in (0, 2):
            phases[i].duration = phases[i].minDur = phases[i].maxDur = float(green)
        tls.setProgramLogic(key, logic)
        tls.setPhaseDuration(key, phases[tls.getPhase(key)].duration)
