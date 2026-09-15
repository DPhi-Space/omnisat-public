import Link from "@docusaurus/Link";
import Layout from "@theme/Layout";

const paths = [
  ["Start from zero", "Install cc-cli, connect to the pilot, and complete your first workload.", "/docs/getting-started"],
  ["Build and run", "Package your program, submit work, and understand every lifecycle phase.", "/docs/guides/workloads"],
  ["Explore capabilities", "See what is available, what is experimental, and which limits apply.", "/docs/concepts/capabilities"]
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
            <p className="eyebrow">OMNICLOUD / CONTROLLED PILOT</p>
            <h1>Build for OmniSat.</h1>
            <p className="hero__copy">
              Learn how to package, run, and observe your software on the OmniSat flatsat environment. Start with no previous OmniCloud knowledge.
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
        <section className="why container">
          <p className="eyebrow">CURRENT ENVIRONMENT</p>
            <h2>Prove the workflow on the ground.</h2>
            <p>
              The controlled pilot runs on a ground-based flatsat that represents OmniSat compute and service interfaces. A pilot run is not evidence of in-orbit execution.
            </p>
            <p>
              The documentation marks workflows that still require flatsat validation, so release-candidate instructions are not mistaken for proven pilot behavior.
            </p>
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
