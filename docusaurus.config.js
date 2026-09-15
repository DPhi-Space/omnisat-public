// @ts-check

/** @type {import('@docusaurus/types').Config} */
const config = {
  title: "OmniCloud",
  tagline: "Customer documentation and command-line tools for satellite workloads.",
  favicon: "img/favicon.svg",
  url: "https://dphi-space.github.io",
  baseUrl: "/omnisat-public/",
  organizationName: "DPhi-Space",
  projectName: "omnisat-public",
  trailingSlash: false,
  onBrokenLinks: "throw",
  themes: ["@docusaurus/theme-mermaid"],
  markdown: {
    mermaid: true,
    hooks: {
      onBrokenMarkdownLinks: "throw"
    }
  },
  i18n: {
    defaultLocale: "en",
    locales: ["en"]
  },
  presets: [
    [
      "classic",
      {
        docs: {
          routeBasePath: "docs",
          sidebarPath: require.resolve("./sidebars.js"),
          editUrl: "https://github.com/DPhi-Space/omnisat-public/tree/main/"
        },
        blog: false,
        theme: {
          customCss: require.resolve("./src/css/custom.css")
        }
      }
    ]
  ],
  themeConfig: {
    image: "img/social-card.svg",
    colorMode: {
      defaultMode: "dark",
      disableSwitch: true,
      respectPrefersColorScheme: false
    },
    navbar: {
      title: "OmniCloud",
      logo: {
        alt: "DPhi Space",
        src: "img/dphi-space-logo.svg"
      },
      items: [
        {
          to: "/docs/getting-started",
          label: "Documentation",
          position: "left"
        },
        {
          href: "https://github.com/DPhi-Space/omnisat-public",
          label: "GitHub",
          position: "right"
        }
      ]
    },
    footer: {
      style: "dark",
      links: [
        {
          title: "Learn",
          items: [
            { label: "Getting Started", to: "/docs/getting-started" },
            { label: "Examples", to: "/docs/examples" },
            { label: "FAQ", to: "/docs/faq" }
          ]
        },
        {
          title: "Project",
          items: [
            {
              label: "Source",
              href: "https://github.com/DPhi-Space/omnisat-public"
            }
          ]
        }
      ],
      copyright: `Copyright ${new Date().getFullYear()} DPhi-Space.`
    },
    prism: {
      additionalLanguages: ["bash", "yaml"]
    },
    mermaid: {
      theme: {
        light: "dark",
        dark: "dark"
      }
    }
  }
};

module.exports = config;
