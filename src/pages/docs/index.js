import Link from "@docusaurus/Link";
import Layout from "@theme/Layout";

const paths = [
  ["Getting started", "Install omnicloud-cli, connect to the pilot, and complete your first workload.", "/docs/getting-started"],
  ["Build an image", "Package your application for OmniCloud.", "/docs/guides/image-builds-storage"],
  ["Run a workload", "Submit work and follow its progress.", "/docs/guides/workloads"],
  ["Retrieve a file", "Downlink an artifact to your workstation.", "/docs/guides/image-builds-storage#6-downlink-the-artifact"],
  ["Troubleshoot a run", "Diagnose failed or stalled runs.", "/docs/guides/troubleshooting"],
  ["Space environment and simulation", "Learn how Softsat models communication, imaging, and shared spacecraft resources.", "/docs/concepts/space-environment"]
];

const accessFormUrl = "https://forms.cloud.microsoft/e/m6kfMzYx7M";

const captureImage = "/img/conops-capture.webp";
const segmentationImage = "/img/conops-segmentation.webp";
const spacecraftImage = "/img/omnisat-earth.webp";
const spacecraftMobileImage = "/img/omnisat-earth-mobile.webp";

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
            srcSet={`${spacecraftMobileImage} 896w, ${spacecraftImage} 1920w`}
            sizes="100vw"
            alt="OmniSat spacecraft above Earth"
            width="1920"
            height="1080"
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
                <a className="button button--lg hero__cta" href={accessFormUrl} target="_blank" rel="noopener noreferrer" aria-label="Request access (opens in a new tab)">
                  Request access
                </a>
              </div>
            </div>
          </div>
        </section>
        <section className="container common-tasks" aria-labelledby="common-tasks">
          <h2 id="common-tasks">Common tasks</h2>
          <div className="paths">
            {paths.map(([title, copy, to]) => (
              <Link className="path-card" to={to} key={title}>
                <h3>{title}</h3>
                <p>{copy}</p>
              </Link>
            ))}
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
      </main>
    </Layout>
  );
}
