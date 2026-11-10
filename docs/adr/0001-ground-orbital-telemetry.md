# Serve authenticated orbital observations from GSM outside satellite contact

Customer orbital inspection reads simulator truth from GSM's independent SoftSat
feed, rather than launching a workload or forwarding an onboard service request.
GSM serves one shared orbital observation to authenticated customers, pairing
source samples by simulator run and simulation time. This intentionally remains
available outside communication windows, while ordinary onboard operations retain
their contact gates.

A narrowly scoped ground token endpoint supports customer login and refresh
independently of the onboard identity path. Keeping identity checks on ground
avoids making telemetry availability depend on satellite contact; an unrestricted
Keycloak proxy or unauthenticated orbital endpoint would unnecessarily widen the
boundary. The CLI uses this route only for orbital reads. All traffic still
passes through GSM, with TLS and tenant-bearing customer token validation.
