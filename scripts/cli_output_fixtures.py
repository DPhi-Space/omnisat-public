"""Fictional, internally related inputs for customer CLI output examples.

No requests are sent. These examples illustrate formatting, not validation of
the features or a tenant's actual plan, usage, capacity, or available models.
"""

from copy import deepcopy

RUN = "01K9A000000000000000000001"
BUILD = "01K9A000000000000000000002"
STATEMENT = "00000000-0000-4000-8000-000000000003"
START = "2026-11-04T10:00:00Z"
END = "2026-11-05T10:00:00Z"
DIGEST = "sha256:" + "a" * 64
IMAGE = "registry.dphi.space/tenant-a/demo/hello:v1"
SPEC = {"components": [{"name": "hello", "mode": "job", "image": IMAGE}]}
RUNNING = {
    "runId": RUN,
    "phase": "Running",
    "acceptedAt": START,
    "components": [{"name": "hello", "phase": "Running"}],
}
SUCCEEDED = {
    **RUNNING,
    "phase": "Succeeded",
    "finishedAt": END,
    "components": [{"name": "hello", "phase": "Succeeded", "exitCode": 0}],
}
COMPUTE = {
    "reservationId": "00000000-0000-4000-8000-000000000001",
    "sourceKind": "workload-run",
    "sourceId": RUN,
    "component": "hello",
    "status": "released",
    "allocations": {"cpuCores": "2", "memoryGib": "4", "gpuAccesses": 0},
    "roundedDurationMinutes": 390,
    "uncertain": False,
    "podName": "example-hello",
    "scheduledAt": "2026-11-05T03:30:00Z",
    "releasedAt": END,
    "confirmationAgeSeconds": 900,
    "uncertainSinceAt": None,
    "corrections": [],
    "lastConfirmedAt": "2026-11-05T09:45:00Z",
    "estimatedThroughAt": END,
}
STORAGE = {
    "reservationId": "00000000-0000-4000-8000-000000000002",
    "volumeName": "default",
    "status": "active",
    "provisionedGib": "5",
    "elapsedHours": "24",
    "observedQuantity": "120",
    "provisionedAt": START,
    "lastObservedAt": END,
    "releasedAt": None,
}
METERS = [
    {
        "meter": "cpu",
        "resourceClass": None,
        "unit": "core_hour",
        "includedQuantity": "10",
        "observedQuantity": "13",
        "remainingIncludedQuantity": "0",
        "overageQuantity": "3",
        "overageEnabled": True,
        "overageLimitQuantity": "5",
        "remainingOverageQuantity": "2",
    },
    {
        "meter": "memory",
        "resourceClass": None,
        "unit": "gibibyte_hour",
        "includedQuantity": "20",
        "observedQuantity": "26",
        "remainingIncludedQuantity": "0",
        "overageQuantity": "6",
        "overageEnabled": True,
        "overageLimitQuantity": None,
        "remainingOverageQuantity": None,
    },
]
USAGE = {
    "tenantId": "tenant-a",
    "periodStartsAt": "2026-11-01T00:00:00Z",
    "periodEndsAt": "2026-12-01T00:00:00Z",
    "enrollmentId": "example-enrollment",
    "planVersionId": "example-plan-v1",
    "evidenceWatermark": END,
    "meters": METERS,
    "storageUsage": {"observedQuantity": "120"},
    "computeReservations": [COMPUTE],
    "storageReservations": [STORAGE],
}
PLAN = {
    "tenantId": "tenant-a",
    "planName": "Example development plan",
    "meterTerms": [
        {
            "meter": "cpu",
            "unit": "core_hour",
            "includedQuantity": "10",
            "overageEnabled": True,
            "overageLimitQuantity": "5",
            "capacityLimit": "2",
        },
        {
            "meter": "memory",
            "unit": "gibibyte_hour",
            "includedQuantity": "20",
            "overageEnabled": True,
            "overageLimitQuantity": None,
            "capacityLimit": "4",
        },
    ],
    "effectiveCapacity": {"cpu": "4", "memory": "8"},
}
CONTROL = {
    "control_availability": "available",
    "accounting_time_status": "trusted",
    "valid_until": "2026-11-05T10:05:00Z",
    "meters": [
        {
            "meter": "cpu",
            "unit": "core_hour",
            "decision": "allow_overage",
            "remaining_included_quantity": "0",
            "overage_quantity": "3",
            "overage_enabled": True,
            "overage_limit_quantity": "5",
            "remaining_overage_quantity": "2",
        },
        {
            "meter": "gpu",
            "unit": "capacity_unit_hour",
            "resource_class": "thor-gpu",
            "decision": "deny_allowance_exhausted",
            "remaining_included_quantity": "0",
            "overage_enabled": False,
            "overage_quantity": "0",
            "overage_limit_quantity": "0",
            "remaining_overage_quantity": "0",
            "uncertain": True,
        },
    ],
}
VOLUME = {
    "name": "results",
    "phase": "Bound",
    "requestedSize": "1Gi",
    "capacity": "1Gi",
    "storageClass": "shared",
    "ownership": "customer",
    "deleting": False,
    "createdAt": START,
    "directoryName": "results",
    "accessPhase": "Ready",
}
EXAMPLES = {}


def example(
    name, command, result=None, *, width=180, excerpt=None, custom=None, **render
):
    EXAMPLES[name] = dict(
        command=command,
        result=deepcopy(result),
        width=width,
        excerpt=excerpt,
        custom=custom,
        render=render,
    )


example("billing-usage", "billing usage", USAGE)
example("billing-usage-json", "billing usage --json", USAGE)
example("billing-details", "billing usage --verbose", USAGE, excerpt="Details")
example(
    "compute-reservations",
    "billing usage --compute",
    USAGE,
    width=240,
    excerpt="Compute Reservations",
)
example("storage-reservations", "billing usage --storage", USAGE, width=240)
uncertain = deepcopy(COMPUTE)
uncertain.update(
    status="release_missing",
    uncertain=True,
    releasedAt=None,
    uncertainSinceAt=END,
    confirmationAgeSeconds=901,
)
example(
    "uncertain-reservation",
    "billing usage --compute --phase release_missing",
    {**USAGE, "computeReservations": [uncertain]},
    width=240,
    excerpt="Compute Reservations",
)
example(
    "reservation-correction",
    "billing usage --compute",
    {
        **USAGE,
        "computeReservations": [
            {
                **COMPUTE,
                "corrections": [
                    {
                        "correctionId": "00000000-0000-4000-8000-000000000003",
                        "correctedReleasedAt": END,
                        "actorSubject": "example-operator",
                        "reason": "Recovered release evidence",
                        "evidence": "example-audit-001",
                        "ratingRevisionId": "00000000-0000-4000-8000-000000000007",
                        "createdAt": END,
                    }
                ],
            }
        ],
    },
    width=240,
    excerpt="Compute Reservation Correction",
)
example("billing-control", "billing control get", CONTROL)
example(
    "billing-control-expired",
    "billing control get",
    {**CONTROL, "valid_until": "2000-01-01T00:00:00Z"},
)
example("billing-plan", "billing plan", PLAN)
example("billing-plan-verbose", "billing plan --verbose", PLAN)
example("billing-control-verbose", "billing control get --verbose", CONTROL)
example(
    "billing-enrollment",
    "billing usage --enrollment",
    {"usage": USAGE, "enrollment": PLAN},
    excerpt="Tenant Enrollment",
)
example(
    "billing-statement",
    "billing statement current --verbose",
    {
        **USAGE,
        "status": "open",
        "ratingVersion": 7,
        "completeness": "unassessed",
        "evidenceGaps": [],
        "attributions": [
            {
                "sourceKind": "workload-run",
                "sourceOperationId": RUN,
                "meter": "cpu",
                "resourceClass": None,
                "observedQuantity": "13",
                "includedQuantity": "10",
                "overageQuantity": "3",
            }
        ],
    },
    width=240,
)
example(
    "billing-statements",
    "billing statement list --limit 1",
    {
        "items": [
            {
                "statementId": STATEMENT,
                "tenantId": "tenant-a",
                "periodStartsAt": "2026-10-01T00:00:00Z",
                "periodEndsAt": "2026-11-01T00:00:00Z",
                "revision": 1,
                "completeness": "unassessed",
                "contentHash": DIGEST,
                "archivedAt": None,
            }
        ],
        "nextCursor": "example-next-page",
    },
)
example(
    "billing-closed-statement",
    f"billing statement get {STATEMENT} --verbose",
    {
        "schemaVersion": 2,
        "statementId": STATEMENT,
        "revision": 1,
        "periodStartsAt": "2026-10-01T00:00:00Z",
        "periodEndsAt": "2026-11-01T00:00:00Z",
        "meters": METERS,
        "contentHash": DIGEST,
        "provenance": {
            "ratingHistory": {
                "periodStartsAt": "2026-10-01T00:00:00Z",
                "throughRatingVersion": 7,
                "throughRatingRevisionId": "00000000-0000-4000-8000-000000000007",
            }
        },
    },
    width=240,
)
example(
    "rating-history",
    f"billing statement history --statement-id {STATEMENT} --limit 1",
    {
        "items": [
            {
                "ratingRevisionId": "00000000-0000-4000-8000-000000000007",
                "ratingVersion": 7,
                "tenantId": "tenant-a",
                "periodStartsAt": "2026-10-01T00:00:00Z",
                "cause": "compute-reservation-correction",
                "earliestOccurrenceAt": "2026-10-15T10:00:00Z",
                "recordedAt": "2026-11-01T10:00:00Z",
                "adjustmentId": None,
            }
        ],
        "nextCursor": "example-next-page",
    },
)
example(
    "run-accepted",
    "run create docs/examples/minimal-workload.yaml --idempotency-key first-run-001",
    {
        "idempotencyKey": "first-run-001",
        "run": {
            **RUNNING,
            "phase": "Pending",
            "components": [{"name": "hello", "phase": "Pending"}],
        },
    },
)
example("run-detail", f"run get {RUN}", SUCCEEDED, detail=True)
pending = {
    **RUNNING,
    "phase": "Pending",
    "components": [
        {
            "name": "gpu-check",
            "phase": "Pending",
            "reason": "GPUUnavailable",
            "message": "GPU capacity is unavailable.",
            "remediation": "Wait for capacity or cancel this run.",
        }
    ],
}
example("run-pending", f"run get {RUN}", pending, detail=True)
example(
    "run-failed",
    f"run get {RUN}",
    {
        **SUCCEEDED,
        "phase": "Failed",
        "components": [
            {
                "name": "hello",
                "phase": "Failed",
                "exitCode": 1,
                "reason": "NonZeroExitCode",
                "message": "The program exited with code 1.",
                "remediation": "Inspect component logs.",
            }
        ],
    },
    detail=True,
)
example("run-wait", f"run wait {RUN}", SUCCEEDED)
example("run-cancel", f"run cancel {RUN}", {**RUNNING, "phase": "Canceling"})
example("run-list", "run list", {"runs": [RUNNING], "nextCursor": "example-next-page"})
example(
    "run-history",
    "run history",
    {"runs": [SUCCEEDED], "nextCursor": None},
    history=True,
)
example("run-empty", "run list", {"runs": [], "nextCursor": None})
example(
    "run-logs",
    f"run logs {RUN}",
    {
        "logs": [
            {
                "timestamp": END,
                "componentName": "hello",
                "line": "OmniCloud workload completed",
            }
        ],
        "nextCursor": "example-next-page",
    },
)
example(
    "workload-list", "workload list", [{"name": "report", "revision": 1, "spec": SPEC}]
)
example(
    "workload-mounts",
    "workload get report",
    {
        "name": "report",
        "revision": 1,
        "spec": {
            "components": [
                {"name": "hello", "mounts": [{"volume": "results", "path": "/output"}]}
            ]
        },
    },
)
example(
    "build-accepted",
    "build create docs/examples/build-storage/image-build.yaml --idempotency-key demo-image-v1",
    {
        "idempotencyKey": "demo-image-v1",
        "build": {
            "buildId": BUILD,
            "phase": "Pending",
            "image": IMAGE,
            "acceptedAt": START,
        },
    },
)
build = {
    "buildId": BUILD,
    "phase": "Succeeded",
    "image": IMAGE,
    "digest": DIGEST,
    "acceptedAt": START,
    "finishedAt": END,
}
example("build-detail", f"build get {BUILD}", build)
example(
    "build-list",
    "build list",
    {"builds": [{**build, "phase": "Running"}], "nextCursor": "example-next-page"},
)
example(
    "build-history",
    "build history",
    {"builds": [build], "nextCursor": None},
    history=True,
)
example(
    "build-logs",
    f"build logs {BUILD}",
    {
        "logs": [
            {"timestamp": END, "componentName": "builder", "line": f"Published {IMAGE}"}
        ],
        "nextCursor": None,
    },
)
example(
    "images",
    "image list --repository demo/hello",
    {
        "artifacts": [
            {
                "repository": "demo/hello",
                "tag": "v1",
                "digest": DIGEST,
                "size": 1048576,
                "pushedAt": END,
            }
        ],
        "truncated": False,
    },
)
example(
    "storage-create",
    "storage create results 1Gi",
    {
        **VOLUME,
        "phase": "Pending",
        "accessPhase": "Pending",
        "capacity": None,
        "directoryName": None,
    },
)
example("storage-get", "storage get results", VOLUME)
example(
    "storage-list",
    "storage list --limit 1",
    {"items": [VOLUME], "nextCursor": "example-next-page"},
)
example(
    "storage-summary",
    "storage summary",
    {
        "activeRequested": {"quantity": "6Gi", "bytes": 6442450944},
        "quotaUsed": {"quantity": "7Gi", "bytes": 7516192768},
        "activeVolumeCount": 2,
        "terminatingVolumeCount": 1,
        "minimumVolumeSize": "1Gi",
        "maximumVolumeSize": "20Gi",
        "customerMaximumTotalSize": "30Gi",
        "namespaceMaximumSize": None,
    },
)
example(
    "storage-delete",
    "storage delete results --yes",
    {"name": "results", "phase": "Deleting"},
)
example(
    "storage-files",
    "storage files default results",
    {"files": [{"path": "results/build-demo.txt", "size": 37}]},
    file_tree_root="results",
)
example("storage-empty", "storage files default results", {"files": []})
for action, operation, local in [
    ("uplink", "uplink", "./input.txt"),
    ("downlink", "downlink", "./build-demo.txt"),
]:
    remote = "inputs/input.txt" if action == "uplink" else "results/build-demo.txt"
    command = (
        f"storage {action} default {local} {remote}"
        if action == "uplink"
        else f"storage {action} default {remote} {local}"
    )
    example(
        f"storage-{action}",
        command,
        {
            "operation": operation,
            "pvc": "default",
            "remotePath": remote,
            "localPath": local,
            "bytes": 37,
        },
    )
example(
    "ai-models",
    "ai models",
    {
        "object": "list",
        "data": [{"id": "example-model", "object": "model", "owned_by": "platform"}],
    },
)
example(
    "ai-chat",
    'ai chat "Summarize these observations" --model example-model',
    {
        "model": "example-model",
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": "The observations show stable battery levels during this test.",
                },
                "finish_reason": "stop",
            }
        ],
    },
)
example("queue", "queue list", custom="queue")
example("help", "help storage", custom="help")
example("wait-progress", f"run wait {RUN}", SUCCEEDED, custom="wait")
example("request-error", "storage get missing-volume", custom="error")
example("exec-session-ended", f"run exec {RUN}", custom="exec")
example(
    "gpu-logs",
    f"run logs {RUN} --component-name gpu-check",
    {
        "logs": [
            {
                "timestamp": END,
                "componentName": "gpu-check",
                "line": "CUDA device: Example accelerator",
            }
        ],
        "nextCursor": None,
    },
)
example("queue-authentication", "workload list", custom="authentication")
example("queue-mode-refusal", "workload list", custom="mode-refusal")
example(
    "transfer-progress",
    "storage uplink default ./input.txt inputs/input.txt",
    custom="transfer",
    width=60,
)
