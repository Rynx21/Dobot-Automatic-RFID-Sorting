class SafetyManager:
    def __init__(self):
        self.emergency_stopped = False
        self.cycle_active = False

    def start_cycle(self):
        if self.emergency_stopped:
            raise RuntimeError("Emergency stop is active")
        if self.cycle_active:
            raise RuntimeError("A sorting cycle is already active")
        self.cycle_active = True

    def end_cycle(self):
        self.cycle_active = False

    def emergency_stop(self):
        self.emergency_stopped = True
        self.cycle_active = False

    def reset(self, physical_estop_released=False):
        if not physical_estop_released:
            raise RuntimeError("Physical emergency stop must be released and inspected")
        self.emergency_stopped = False
        self.cycle_active = False
