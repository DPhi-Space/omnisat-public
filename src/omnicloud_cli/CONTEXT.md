# CLI

The customer command shell submits service commands and reports their outcomes.

## Language

**Spacecraft dashboard**:
The Grafana view of telemetry for a selected spacecraft.

**Operation**:
A service action submitted from the interactive queue or as a one-shot command.
Its mode is captured at submission.

**Operation summary**:
The last observed local state and timing of a submitted operation. A summary
can identify a Run returned by the operation.

**Workload Run**:
An execution of a workload accepted by OmniCloud. A Run has its own phase
after the operation that submitted it has finished.

**Mode queue**:
The FIFO for one operation type in one captured mode. DEV and REAL queues progress independently, with at most one active operation in each.

**Command queue**:
A mode queue for service operations other than storage transfers.

**Uplink queue**:
A mode queue for storage uploads. In REAL mode it waits for usable S-band capacity.

**Downlink queue**:
A mode queue for storage downloads. In REAL mode it waits for usable X-band capacity.

**GEO ISL**:
The geostationary intersatellite link used for REAL commands. Storage transfers use their own radio capacity.

**Active operation**:
The operation authenticating, waiting, or executing in one queue. Up to six operations may be active, one per mode queue.

**Paused queue**:
A queue that cannot dispatch another operation until explicitly resumed. Pausing does not stop an active operation.

**Unknown outcome**:
A command outcome where remote work may have taken effect but completion cannot be established. It requires inspection, pauses its owning mode queue, and is never automatically replayed.


**Orbital observation**:
A satellite's simulated position, velocity and ground location at one observation
time within one simulator run. It is distinct from telemetry received over a
satellite communication link and from retained historical telemetry.

**Simulation time**:
The time within a simulator run at which an observation was published. It can
advance at a different rate from wall-clock time or stop while a simulation is paused.

**Stale orbital observation**:
A previously complete orbital observation that no longer provides evidence of
current simulator state. Its values and observation time remain historical facts.


**OmniCloud access**:
Workstation connectivity to OmniCloud services, separate from protection or
management of the workstation's unrelated network activity.

**Ground endpoint**:
The service entry point used by a workstation to communicate with OmniCloud.
It is distinct from the workstation's own local network services.

**Customer Account**:
The identity a person uses to sign in to public OmniCloud. Each account belongs
to exactly one Tenant.

**Tenant User**:
The human identity under which the onboard system authorizes and audits requests.

**Account Link**:
An operator-approved association between a Customer Account and its onboard
Tenant User in the same Tenant.

**Station catalogue**:
The verified simulated ground stations and their locations for one simulator run.

**Band capability**:
A verified radio band and direction configured for a station in the selected run.

**Link observation**:
A time-stamped report of GEO ISL or radio link state. A current radio observation
may identify its active station within the same simulator run.
