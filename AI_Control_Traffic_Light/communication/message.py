"""Link-specific traffic information sent to a neighboring agent."""
from dataclasses import dataclass, field

@dataclass
class AgentMessage:
    sender_id: str
    timestamp: float
    queue_by_direction: dict = field(default_factory=dict)
    total_waiting: float = 0.0
    mean_occupancy: float = 0.0
    current_phase: str = "NS_GREEN"
    phase_elapsed: float = 0.0
    downstream_capacity: float = 0.0
    spillback_pressure: float = 0.0
    prev_action: int = 0
    has_data: bool = True

    def to_dict(self):
        from dataclasses import asdict
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        fields = cls.__dataclass_fields__
        return cls(**{k: v for k, v in data.items() if k in fields})
