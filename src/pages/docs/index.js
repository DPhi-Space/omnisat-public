import Link from "@docusaurus/Link";
import Layout from "@theme/Layout";

const paths = [
  ["Getting started", "Install omnicloud-cli, connect to the pilot, and complete your first workload.", "/docs/getting-started"],
  ["Run workloads", "Package your program, submit work, and understand every lifecycle phase.", "/docs/guides/workloads"],
  ["Space environment and simulation", "Learn how Softsat models communication, imaging, and shared spacecraft resources.", "/docs/concepts/space-environment"]
];

const accessFormUrl = "https://forms.cloud.microsoft/e/m6kfMzYx7M";

const captureImage = "/img/conops-capture.webp";
const segmentationImage = "/img/conops-segmentation.webp";
const spacecraftImage = "/img/omnisat-earth.webp";

export default function Home() {
  return (
    <Layout
      title="Customer documentation"
      description="OmniCloud customer documentation and command-line tools."
    >
      <main className="omnicloud-home">
        <section className="hero">
          <img
            className="hero__image"
            src={spacecraftImage}
            alt="OmniSat spacecraft above Earth"
            width="1400"
            height="788"
          />
          <div className="hero__grid">
            <p className="eyebrow">OMNICLOUD / CONTROLLED PILOT</p>
            <h1>Build for OmniSat.</h1>
            <div className="hero__intro">
              <p className="hero__copy">
                Develop and test space applications in the OmniCloud test environment. Start with no previous OmniCloud knowledge.
              </p>
              <div className="hero__actions">
                <Link className="button button--lg hero__cta" to="/docs/getting-started">
                  Getting started
                </Link>
                <a className="button button--lg hero__cta" href="#request-access">
                  Request access
                </a>
              </div>
            </div>
          </div>
        </section>
        <section className="why container" aria-labelledby="imaging-conops">
          <h2 id="imaging-conops">
            <Link className="conops-link" to="/docs/examples/conops-imaging">Full pipeline imaging to insight</Link>
          </h2>
          <p>Follow a workload from a simulated spacecraft capture to processed files on your workstation.</p>
          <ol className="conops-flow">
            <li>
              <h3>Capture</h3>
              <p>Request a simulated image capture.</p>
              <img className="conops-visual" src={captureImage} alt="Grayscale overhead view of a river and town" loading="lazy" />
            </li>
            <li>
              <h3>Segment</h3>
              <p>Segment the image on the GPU with MobileSAM.</p>
              <img className="conops-visual" src={segmentationImage} alt="The same scene with colored segmentation masks" loading="lazy" />
            </li>
            <li>
              <h3>Describe</h3>
              <p>Ask an LLM for an image description.</p>
              <div className="conops-visual conops-report">
                <img src={captureImage} alt="" loading="lazy" />
                <div><strong>Sample report</strong><p>A broad river curves past a compact town and surrounding fields.</p></div>
              </div>
            </li>
            <li>
              <h3>Downlink</h3>
              <p>Retrieve the capture, overlay, and report.</p>
              <div className="conops-visual conops-files">
                <span><img src={captureImage} alt="" loading="lazy" />capture.tif</span>
                <span><img src={segmentationImage} alt="" loading="lazy" />segmented.png</span>
                <span className="conops-file-report">report.txt</span>
              </div>
            </li>
          </ol>
        </section>
        <section className="why container">
          <p className="eyebrow">CURRENT ENVIRONMENT</p>
            <h2>Develop and test on the ground.</h2>
            <p>
              Softsat simulates spacecraft behavior on the ground. Its simulation fidelity is continually improving. See <Link to="/docs/concepts/space-environment">Space environment and simulation</Link> before planning those workflows.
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
        <section className="request-access container" id="request-access" aria-labelledby="request-access-heading">
          <h2 id="request-access-heading">Request access</h2>
          <p>Tell us about yourself and your intended use. Our team will review your request and contact you with the next steps.</p>
          <iframe
            className="request-access__form"
            title="OmniCloud access request form"
            src={`${accessFormUrl}?embed=true`}
            loading="lazy"
          />
          <p>
            Having trouble with the embedded form?{" "}
            <a href={accessFormUrl} target="_blank" rel="noopener noreferrer">Open the form in a new tab</a>.
          </p>
        </section>
      </main>
    </Layout>
  );
}
