from abc import abstractmethod, ABC
from typing import Iterable

from cicore.v1.commons import Plan, Deal, Device, Carrier, Category
from datetime import date


class DBAPI(ABC):

    @abstractmethod
    def getExecutionStatus(self, carrier:Carrier, category:Category, executionOn:date):
        pass

    @abstractmethod
    def saveExecutionStatus(self, carrier:Carrier, category:Category, executionOn:date, status:str):
        pass

    @abstractmethod
    def saveData(self, plans:Iterable[Plan|Deal|Device]):
        pass

