// @ts-check

const { themes: prismThemes } = require("prism-react-renderer");

/** @type {import('@docusaurus/types').Config} */
const config = {
  title: "OmniCloud",
  tagline: "Customer documentation and command-line tools for the OmniCloud controlled pilot.",
  favicon: "favicon.ico",
  headTags: [
    ...[16, 32, 48].map((size) => ({
      tagName: "link",
      attributes: {
        rel: "icon",
        type: "image/png",
        sizes: `${size}x${size}`,
        href: `/favicon-${size}x${size}.png`
      }
    })),
    {
      tagName: "link",
      attributes: {
        rel: "apple-touch-icon",
        sizes: "180x180",
        href: "/apple-touch-icon.png"
      }
    },
    {
      tagName: "link",
      attributes: { rel: "manifest", href: "/site.webmanifest" }
    },
    {
      tagName: "meta",
      attributes: { name: "application-name", content: "OmniCloud" }
    }
  ],
  url: "https://omnisat.dphispace.com",
  baseUrl: "/",
  organizationName: "DPhi-Space",
  projectName: "omnisat-public",
  trailingSlash: false,
  onBrokenLinks: "throw",
  themes: [
    "@docusaurus/theme-mermaid",
    [
      require.resolve("@easyops-cn/docusaurus-search-local"),
      {
        hashed: "filename",
        language: "en",
        docsRouteBasePath: "/docs",
        indexDocs: true,
        indexBlog: false,
        indexPages: false,
        searchBarPosition: "right"
      }
    ]
  ],
  plugins: [require.resolve('./scripts/publication-plugin.cjs')],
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
          exclude: ["**/_*.{js,jsx,ts,tsx,md,mdx}", "**/_*/**", "**/*.test.{js,jsx,ts,tsx}", "**/__tests__/**", "adr/**"],
          sidebarPath: require.resolve("./sidebars.js"),
          beforeDefaultRemarkPlugins: [require("./scripts/publication.cjs").referenceLinks]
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
        src: "img/dphi-space-logo.svg",
        href: "/docs"
      },
      items: [
        {
          to: "/docs/getting-started",
          label: "Getting started",
          position: "left"
        },
        {
          href: "https://github.com/DPhi-Space/omnisat-public",
          label: "GitHub",
          position: "right",
          className: "navbar-github-link"
        }
      ]
    },
    footer: {
      style: "dark",
      links: [
        {
          title: "Learn",
          items: [
            { label: "Getting started", to: "/docs/getting-started" },
            { label: "Pilot capabilities", to: "/docs/concepts/capabilities" },
            { label: "Examples", to: "/docs/examples" },
            { label: "Frequently asked questions", to: "/docs/faq" }
          ]
        },
        {
          title: "Support",
          items: [
            {
              label: "software@dphispace.com",
              href: "mailto:software@dphispace.com"
            }
          ]
        }
      ],
      copyright: `Copyright ${new Date().getFullYear()} DPhi-Space.`
    },
    prism: {
      theme: prismThemes.github,
      darkTheme: prismThemes.dracula,
      additionalLanguages: ["bash", "yaml"]
    },
    mermaid: {
      theme: {
        light: "default",
        dark: "dark"
      }
    }
  }
};

module.exports = config;
