"""Connection owner for the SUMO TraCI runtime.

Domain access is forwarded for the existing signal, demand and observation
components while those interfaces are narrowed. Only this module starts,
steps and closes the underlying TraCI connection.
"""
from __future__ import annotations

from typing import Any, Optional, Sequence


class _VehiclePort:
    """Keep public vType identity when native per-vehicle setters clone a type."""
    def __init__(self,owner):self._owner=owner

    def getTypeID(self,vid):
        native=self._owner._module.vehicle.getTypeID(vid)
        return self._owner._vehicle_type_identity.get(vid,native)

    def remove(self,vid,*args,**kwargs):
        result=self._owner._module.vehicle.remove(vid,*args,**kwargs)
        self._owner._vehicle_type_identity.pop(vid,None)
        return result

    def __getattr__(self,name):return getattr(self._owner._module.vehicle,name)


class TraCIAdapter:
    def __init__(self, module: Optional[Any] = None) -> None:
        if module is None:
            import traci  # type: ignore

            module = traci
        self._module = module
        self._connected = False
        self._vehicle_type_identity = {}
        self.vehicle = _VehiclePort(self)

    def preserve_vehicle_type_identity(self,vid):
        if vid not in self._vehicle_type_identity:
            self._vehicle_type_identity[vid]=self._module.vehicle.getTypeID(vid)

    @property
    def connected(self) -> bool:
        return self._connected

    def connect(self, command: Sequence[str]) -> None:
        if self._connected:
            raise RuntimeError("TraCI connection is already active")
        try:
            self._module.start(list(command))
        except Exception:
            # TraCI may have opened a socket before start() reports failure.
            try:
                self._module.close()
            except Exception:
                pass
            raise
        self._connected = True

    def simulation_step(self) -> None:
        if not self._connected:
            raise RuntimeError("TraCI connection is not active")
        self._module.simulationStep()
        for vid in self._module.simulation.getArrivedIDList() if self._vehicle_type_identity else ():
            self._vehicle_type_identity.pop(vid,None)

    def close(self) -> None:
        if not self._connected:
            return
        try:
            self._module.close()
        finally:
            self._connected = False
            self._vehicle_type_identity.clear()

    def __getattr__(self, name: str) -> Any:
        # Compatibility port: existing components receive this adapter, never
        # the module owning the socket. New code should use explicit methods.
        if name in {"start", "simulationStep"}:
            raise AttributeError(f"Use TraCIAdapter lifecycle method for {name}")
        return getattr(self._module, name)
