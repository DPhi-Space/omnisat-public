/** @type {import('@docusaurus/plugin-content-docs').SidebarsConfig} */
const sidebars = {
  // Reorder these items to change the documentation sidebar and previous/next links.
  documentation: [
    "getting-started",
    "documentation-status",
    "guides/agent-onboarding",
    "impact-notes",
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
        "guides/troubleshooting",
      ],
    },
    {
      type: "category",
      label: "Reference",
      items: [
        "reference/omnicloud-cli",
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
        {
          type: "category",
          label: "Full-pipeline imaging CONOPS",
          items: [
            "examples/conops-imaging/README",
            "examples/conops-imaging/reference/application",
            "examples/conops-imaging/reference/dockerfile",
            "examples/conops-imaging/reference/image-build",
            "examples/conops-imaging/reference/workload",
          ],
        },
        "examples/ai/README",
        "examples/gpu/README",
        "examples/image-builds/README",
        "examples/workloads/README",
      ],
    },
    "faq",
  ],
};

module.exports = sidebars;
