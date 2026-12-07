from abc import ABC, abstractmethod


class RfidReaderInterface(ABC):
    @abstractmethod
    def connect(self):
        raise NotImplementedError

    @abstractmethod
    def read_uid(self, timeout_seconds=2):
        raise NotImplementedError

    @abstractmethod
    def status(self):
        raise NotImplementedError

    @abstractmethod
    def close(self):
        raise NotImplementedError
