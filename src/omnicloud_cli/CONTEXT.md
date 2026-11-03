# CLI

The customer command shell submits service commands and reports their outcomes.

## Language

**Queued command**:
An accepted service command identified within one CLI session, with its captured inputs and execution record.

**Pending command**:
A queued command whose service execution has not started and which can still be removed.

**Active command**:
The single queued command currently authenticating or executing service requests.

**Paused queue**:
A command queue that cannot start another command until the operator explicitly resumes it. An authentication pause also requires corrected credentials.

**Unknown outcome**:
A command outcome where remote work may have taken effect but completion cannot be established. It requires inspection and is never automatically replayed.
