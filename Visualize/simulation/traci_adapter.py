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
        if self._owner._shared_vehicle_subscriptions is not None:
            self._owner._shared_vehicle_subscriptions.pop(vid, None)
        return result

    def subscribe(self, vid, varIDs, *args, **kwargs):
        if self._owner._shared_vehicle_subscriptions is not None:
            # A second consumer's subscribe replaces the native subscription.
            # Union the variable sets only in opt-in measurement mode.
            variables = self._owner._shared_vehicle_subscriptions.setdefault(vid, set())
            variables.update(varIDs)
            varIDs = tuple(sorted(variables))
        return self._owner._module.vehicle.subscribe(vid, varIDs, *args, **kwargs)

    def __getattr__(self,name):return getattr(self._owner._module.vehicle,name)


class TraCIAdapter:
    def __init__(self, module: Optional[Any] = None) -> None:
        if module is None:
            import traci  # type: ignore

            module = traci
        self._module = module
        self._connected = False
        self._vehicle_type_identity = {}
        self._shared_vehicle_subscriptions = None
        self._dirty_tls = set()
        self.vehicle = _VehiclePort(self)

    def enable_shared_vehicle_subscriptions(self):
        self._shared_vehicle_subscriptions = {}
        self.trafficlight = _SignalPort(self)
        self.simulation = _SimulationPort(self)

    def take_changed_tls(self):
        changed = self._dirty_tls
        self._dirty_tls = set()
        return changed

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
        if self._shared_vehicle_subscriptions is not None:
            self.simulation.clear()
        for vid in self._module.simulation.getArrivedIDList() if self._vehicle_type_identity else ():
            self._vehicle_type_identity.pop(vid,None)
        if self._shared_vehicle_subscriptions is not None:
            for vid in self.simulation.getArrivedIDList():
                self._shared_vehicle_subscriptions.pop(vid, None)

    def close(self) -> None:
        if not self._connected:
            return
        try:
            self._module.close()
        finally:
            self._connected = False
            self._vehicle_type_identity.clear()
            if self._shared_vehicle_subscriptions is not None:
                self._shared_vehicle_subscriptions.clear()

    def __getattr__(self, name: str) -> Any:
        # Compatibility port: existing components receive this adapter, never
        # the module owning the socket. New code should use explicit methods.
        if name in {"start", "simulationStep"}:
            raise AttributeError(f"Use TraCIAdapter lifecycle method for {name}")
        return getattr(self._module, name)


class _SignalPort:
    """Track successful controller writes so collectors do not poll TLS twice/step."""
    def __init__(self, owner):
        self.owner = owner

    def __getattr__(self, name):
        method = getattr(self.owner._module.trafficlight, name)
        if not name.startswith("set"):
            return method
        def changed(tls_id, *args, **kwargs):
            result = method(tls_id, *args, **kwargs)
            self.owner._dirty_tls.add(tls_id)
            return result
        return changed


class _SimulationPort:
    """Reuse immutable step events read by demand, legacy trips and measurements."""
    _CACHED = frozenset(("getTime", "getDepartedIDList", "getArrivedIDList",
                         "getStartingTeleportIDList", "getEndingTeleportIDList", "getArrivedNumber"))

    def __init__(self, owner):
        self.owner, self.values = owner, {}

    def clear(self):
        self.values.clear()

    def __getattr__(self, name):
        method = getattr(self.owner._module.simulation, name)
        if name not in self._CACHED:
            return method
        def cached():
            if name not in self.values:
                self.values[name] = method()
            return self.values[name]
        return cached
