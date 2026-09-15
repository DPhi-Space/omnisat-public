import Link from "@docusaurus/Link";
import Layout from "@theme/Layout";

const paths = [
  ["Start", "Get a Tenant User connected and submit a first finite workload.", "/docs/getting-started"],
  ["Understand", "Learn the workload, build, storage, capability, and telemetry model.", "/docs/concepts"],
  ["Operate", "Use practical guides, reference material, and troubleshooting steps.", "/docs/guides/workloads"]
];

export default function Home() {
  return (
    <Layout
      title="Customer documentation"
      description="OmniCloud customer documentation and command-line tools."
    >
      <main>
        <section className="hero">
          <div className="hero__grid">
            <p className="eyebrow">OMNICLOUD / CUSTOMER PLATFORM</p>
            <h1>Run workloads closer to the mission.</h1>
            <p className="hero__copy">
              Build, run, observe, and retrieve tenant workloads through one customer gateway.
            </p>
            <div className="hero__actions">
              <Link className="button button--primary button--lg" to="/docs/getting-started">
                Read the docs
              </Link>
              <a className="button button--outline button--lg" href="https://github.com/DPhi-Space/omnisat-public">
                View source
              </a>
            </div>
          </div>
        </section>
        <section className="paths container">
          {paths.map(([title, copy, to], index) => (
            <Link className="path-card" to={to} key={title}>
              <span className="path-card__number">0{index + 1}</span>
              <h2>{title}</h2>
              <p>{copy}</p>
              <span className="path-card__link">Open section</span>
            </Link>
          ))}
        </section>
      </main>
    </Layout>
  );
}
