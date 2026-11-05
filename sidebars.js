/** @type {import('@docusaurus/plugin-content-docs').SidebarsConfig} */
const sidebars = {
  // Reorder these items to change the documentation sidebar and previous/next links.
  documentation: [
    "getting-started",
    {
      type: "category",
      label: "Understand OmniCloud",
      items: ["concepts/platform", "concepts/space-environment", "concepts/capabilities"],
    },
    {
      type: "category",
      label: "Core concepts",
      items: [
        "concepts/workload-lifecycle",
        "concepts/images",
        "concepts/storage",
        "concepts/observability",
        "concepts/glossary",
      ],
    },
    {
      type: "category",
      label: "Billing",
      items: ["billing/usage"],
    },
    {
      type: "category",
      label: "Guides",
      items: [
        "guides/workloads",
        "guides/image-builds-storage",
        "guides/workload-api",
        "guides/ai-gpu",
        "guides/imaging",
        "guides/telemetry",
        "guides/relay-downlink",
        "guides/troubleshooting",
      ],
    },
    {
      type: "category",
      label: "Reference",
      items: [
        "reference/cc-cli",
        "reference/cli-output",
        "reference/workload-manifest",
        "reference/build-manifest",
        "reference/lifecycles",
        "reference/capability-matrix",
        "reference/http-api",
      ],
    },
    {
      type: "category",
      label: "Examples",
      items: [
        "examples/README",
        "examples/build-storage/README",
        "examples/telemetry/README",
        "examples/imaging/README",
        "examples/conops-imaging/README",
        "examples/ai/README",
        "examples/gpu/README",
        "examples/image-builds/README",
        "examples/workloads/README",
        "examples/agent/README",
      ],
    },
    "faq",
  ],
};

module.exports = sidebars;
