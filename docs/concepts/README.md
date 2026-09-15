# Concepts

OmniCloud accepts tenant-scoped intent through the customer gateway and reconciles it asynchronously.

```mermaid
flowchart LR
  U[Customer and cc-cli] --> G[https://api.dphi.space]
  G --> A[Authenticated tenant API]
  A --> R[Accepted workload run or image build]
  R --> O[Status, logs, artifacts]
  O --> U
```

Read the [platform capabilities](platform.md), [glossary](glossary.md), [workload lifecycle](workload-lifecycle.md), [capabilities](capabilities.md), [images and storage](images-storage.md), and [observability](observability.md).
