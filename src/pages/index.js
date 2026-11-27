import Link from "@docusaurus/Link";
import Layout from "@theme/Layout";

const paths = [
  ["Getting started", "Install omnicloud-cli, connect to the pilot, and complete your first workload.", "/docs/getting-started"],
  ["Run workloads", "Package your program, submit work, and understand every lifecycle phase.", "/docs/guides/workloads"],
  ["Space environment and simulation", "Learn how Softsat models communication, imaging, and shared spacecraft resources.", "/docs/concepts/space-environment"],
  ["Pilot capabilities", "See what is available, what is experimental, and which limits apply.", "/docs/concepts/capabilities"]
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
              Develop and test space applications in the OmniCloud test environment. Start with no previous OmniCloud knowledge.
            </p>
            <div className="hero__actions">
              <Link className="button button--primary button--lg" to="/docs/getting-started">
                Getting started
              </Link>
              <a className="button button--outline button--lg" href="https://github.com/DPhi-Space/omnisat-public">
                View source
              </a>
            </div>
          </div>
        </section>
        <section className="why container" aria-labelledby="imaging-conops">
          <h2 id="imaging-conops">
            <Link to="/docs/examples/conops-imaging">Full-pipeline imaging CONOPS</Link>
          </h2>
          <p>Follow a workload from a simulated spacecraft capture to processed files on your workstation.</p>
          <ol className="conops-flow">
            <li>Request a simulated image capture.</li>
            <li>Segment the image on the GPU with MobileSAM.</li>
            <li>Ask an LLM for an image description.</li>
            <li>Downlink the capture, segmentation overlay, and report.</li>
          </ol>
        </section>
        <section className="why container">
          <p className="eyebrow">CURRENT ENVIRONMENT</p>
            <h2>Develop and test on the ground.</h2>
            <p>
              Softsat simulates spacecraft behavior on the ground. Its simulation fidelity is continually improving.
            </p>
            <p>
              Communication and imaging share spacecraft resources, so their timing can affect one another. See <Link to="/docs/concepts/space-environment">Space environment and simulation</Link> before planning those workflows.
            </p>
        </section>
        <section className="paths container">
          {paths.map(([title, copy, to]) => (
            <Link className="path-card" to={to} key={title}>
              <h2>{title}</h2>
              <p>{copy}</p>
            </Link>
          ))}
        </section>
      </main>
    </Layout>
  );
}
