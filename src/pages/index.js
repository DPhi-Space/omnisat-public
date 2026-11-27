import Link from "@docusaurus/Link";
import Layout from "@theme/Layout";

const paths = [
  ["Start from zero", "Install omnicloud-cli, connect to the pilot, and complete your first workload.", "/docs/getting-started"],
  ["Build and run", "Package your program, submit work, and understand every lifecycle phase.", "/docs/guides/workloads"],
  ["Understand the environment", "Learn how the ground-based flatsat models communication, imaging, and shared spacecraft resources.", "/docs/concepts/space-environment"],
  ["Explore capabilities", "See what is available, what is experimental, and which limits apply.", "/docs/concepts/capabilities"]
];

export default function Home() {
  return (
    <Layout
      title="Customer documentation"
      description="OmniCloud customer documentation and command-line tools."
    >
      <main className="omnicloud-home">
        <section className="hero">
          <div className="hero__grid">
            <p className="eyebrow">OMNICLOUD / CONTROLLED PILOT</p>
            <h1>Build for OmniSat.</h1>
            <p className="hero__copy">
              Develop and test space applications on the OmniSat ground-based flatsat environment. Start with no previous OmniCloud knowledge.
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
            <h2>Develop and test on the ground.</h2>
            <p>
              The current flatsat reproduces spacecraft behavior on the ground. Its simulation fidelity is continually improving.
            </p>
            <p>
              Communication and imaging share spacecraft resources, so their timing can affect one another. Read about the <Link to="/docs/concepts/space-environment">space environment and simulation</Link> before planning those workflows.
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
