import Image from "next/image";

const features = [
  { number: "01", title: "Clear ownership", copy: "Risk controls belong to the money manager, with trader access designed to stay focused." },
  { number: "02", title: "Defined guardrails", copy: "Daily loss, position limits, and fixed lot sizing are planned as explicit account rules." },
  { number: "03", title: "Account visibility", copy: "A single workspace for balance, equity, open trades, and trading history." },
];

export default function Home() {
  return (
    <main className="shell">
      <nav className="nav wrap" aria-label="Main navigation">
        <a className="brand" href="#top" aria-label="TradeGuardian home"><Image src="/logo.png" alt="" width={38} height={38} className="small-brand-logo" /><span>TradeGuardian</span></a>
        <a className="nav-login" href="/login">SIGN IN ↗</a>
      </nav>

      <section className="hero wrap" id="top">
        <div className="hero-copy">
          <div className="eyebrow"><span className="eyebrow-line" /> CONTROL THE RISK. KEEP THE CLARITY.</div>
          <h1>Trading with<br /><em>guardrails.</em></h1>
          <p className="intro">A considered workspace for account oversight and disciplined risk management. Built around clear roles, defined limits, and a human-readable view of what matters.</p>
          <div className="hero-actions"><a className="primary-link" href="#principles">Explore the approach <span>↗</span></a><span className="build-label">FOUNDATION · STEP 01</span></div>
        </div>

        <div className="preview" aria-label="Account status preview; no broker account is connected">
          <div className="preview-top"><div><div className="overline">ACCOUNT OVERVIEW</div><div className="preview-title">Your trading workspace</div></div><span className="status"><i /> NOT CONNECTED</span></div>
          <div className="preview-rule" />
          <div className="metrics">
            <div><div className="metric-label">BALANCE</div><div className="metric-value muted">— — —</div><div className="metric-foot">Awaiting account connection</div></div>
            <div><div className="metric-label">EQUITY</div><div className="metric-value muted">— — —</div><div className="metric-foot">No live data available</div></div>
          </div>
          <div className="risk-head"><span>RISK CONTROLS</span><span className="lock">◈ &nbsp; MANAGER CONTROLLED</span></div>
          <div className="control-row"><span>Daily loss limit</span><span className="control-value">Not configured <b>—</b></span></div>
          <div className="control-row"><span>Maximum positions</span><span className="control-value">Not configured <b>—</b></span></div>
          <div className="preview-bottom"><span className="pulse" />&nbsp; Protection status <b>NOT ACTIVE</b></div>
          <div className="preview-corner">TG / 001</div>
        </div>
        <div className="hero-index">01 <span>/</span> 03</div>
      </section>

      <section className="principles wrap" id="principles">
        <div className="section-heading"><div className="eyebrow"><span className="eyebrow-line" /> BUILT AROUND ACCOUNTABILITY</div><p>Good controls start with knowing who can change them.</p></div>
        <div className="feature-grid">{features.map((item) => <article className="feature" key={item.number}><span className="feature-number">{item.number}</span><h2>{item.title}</h2><p>{item.copy}</p><span className="feature-arrow">↗</span></article>)}</div>
      </section>

      <footer className="footer wrap"><a className="brand footer-brand" href="#top"><Image src="/logo.png" alt="" width={28} height={28} className="small-brand-logo" /><span>TradeGuardian</span></a><span>INITIALIZATION BUILD <b>·</b> NO BROKER CONNECTION</span><span>© 2026 TRADEGUARDIAN</span></footer>
    </main>
  );
}
