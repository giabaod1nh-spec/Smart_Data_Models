# Recorded SUMO cycle provenance

`current-sumo-cycle.json` is the existing historical capture, unchanged by the AI integration.
Its matching catalog is archived in `current-sumo-cycle.catalog.json`, extracted byte-for-byte
from `Visualize/generated/network_topology_catalog.json` at commit `e10e5b2e610ba97e9b668940fd8e730b29d83508`,
the commit that introduced the capture.

Catalog SHA-256: `cef5864cd061ed1a5e32b428a52d12f7e12c7c83aae71980d99df9bf36878be3`.
V1 topology digest: `v1:sha256:ade7ab048d8110ed9bf920696fdfa3d78191e46ac365eecc7af49ca6412b1837`.

The recorded observations and publisher tests use this archived catalog. Tests that
generate new canonical cycles still use the current runtime catalog. This preserves
the capture's identity when the active network changes.
