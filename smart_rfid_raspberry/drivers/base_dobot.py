from abc import ABC, abstractmethod


class DobotControllerInterface(ABC):
    @abstractmethod
    def connect(self):
        raise NotImplementedError

    @abstractmethod
    def status(self):
        raise NotImplementedError

    @abstractmethod
    def move_to(self, position_name):
        raise NotImplementedError

    @abstractmethod
    def suction(self, enabled):
        raise NotImplementedError

    @abstractmethod
    def emergency_stop(self):
        raise NotImplementedError

    @abstractmethod
    def close(self):
        raise NotImplementedError
