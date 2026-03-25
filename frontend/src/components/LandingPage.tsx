interface LandingPageProps {
  onStart: () => void;
  onTryMvp: () => void;
}

interface PricingPlan {
  name: string;
  price: string;
  action: string;
  featured?: boolean;
  features: string[];
}

const pricingPlans: PricingPlan[] = [
  {
    name: "Free",
    price: "£0",
    action: "Get Started",
    features: ["3 Reports per month", "IFRS Basic framework", "Email support"]
  },
  {
    name: "Starter",
    price: "£50",
    action: "Start Free Trial",
    features: ["10 Reports per month", "IFRS & FRS frameworks", "Priority support"]
  },
  {
    name: "Builder",
    price: "£100",
    action: "Start Free Trial",
    featured: true,
    features: ["25 Reports per month", "All frameworks", "API access", "Collaborative workspaces"]
  },
  {
    name: "Pro",
    price: "£200",
    action: "Contact Sales",
    features: ["50 Reports per month", "Unlimited reports", "Custom frameworks", "Dedicated manager"]
  },
  {
    name: "Elite",
    price: "£300",
    action: "Contact Enterprise",
    features: ["100 Reports per month", "Everything in Pro", "Custom SLA", "Enterprise security"]
  }
];

export function LandingPage({ onStart, onTryMvp }: LandingPageProps) {
  return (
    <main className="lp">
      <header className="lp-nav-wrap">
        <div className="lp-nav">
          <div className="lp-brand"><span className="bolt">⚡</span> Sparkz</div>
          <nav className="lp-links">
            <a href="#features">Features</a>
            <a href="#pricing">Pricing</a>
            <a href="#">Resources</a>
          </nav>
          <div className="lp-actions">
            <button className="secondary">Login</button>
            <button onClick={onStart}>Get Started</button>
          </div>
        </div>
      </header>

      <section className="lp-hero">
        <div>
          <span className="pill">AI-Powered Compliance</span>
          <h1>
            Automate your <span>disclosure</span> checklists with AI.
          </h1>
          <p>
            Upload financial statements, select your framework, and get instant compliance insights.
            Save hours of manual review.
          </p>
          <div className="row" style={{ marginTop: 18 }}>
            <button onClick={onStart}>Start your free analysis</button>
            <button className="secondary" onClick={onTryMvp}>Book a demo</button>
          </div>
          <p className="small" style={{ marginTop: 14 }}>Trusted by 500+ accounting firms</p>
        </div>
        <div className="lp-hero-card-wrap">
          <div className="lp-browser-card">
            <div className="lp-browser-top">
              <span />
              <span />
              <span />
            </div>
            <div className="lp-browser-img" />
            <div className="lp-float-score">98.4% Verified</div>
          </div>
        </div>
      </section>

      <section className="lp-section" id="features">
        <div className="lp-title-wrap">
          <h2>Streamline Your Compliance Workflow</h2>
          <p>Everything you need to manage financial reporting disclosures in one secure, AI-powered platform.</p>
        </div>
        <div className="feature-grid">
          <article className="card">
            <h3>Automated Extraction</h3>
            <p className="small">AI reads your PDFs and spreadsheets and maps data to disclosure requirements.</p>
          </article>
          <article className="card">
            <h3>Framework Checks</h3>
            <p className="small">Built-in intelligence for IFRS, FRS, and US GAAP with updated rule checks.</p>
          </article>
          <article className="card">
            <h3>Export-Ready Reports</h3>
            <p className="small">Generate audit-ready Excel/PDF outputs for your workpapers and final reports.</p>
          </article>
        </div>
      </section>

      <section className="lp-section" id="pricing">
        <div className="lp-title-wrap">
          <h2>Simple, scalable pricing</h2>
          <p>Choose the plan that fits your firm's volume. No hidden setup fees.</p>
        </div>
        <div className="lp-pricing-grid">
          {pricingPlans.map((plan) => (
            <article key={plan.name} className={`lp-plan ${plan.featured ? "featured" : ""}`}>
              {plan.featured && <span className="lp-popular">Most Popular</span>}
              <h4>{plan.name}</h4>
              <div className="lp-price">{plan.price}<small>/mo</small></div>
              <button className={plan.featured ? "" : "secondary"}>{plan.action}</button>
              <ul>
                {plan.features.map((feature) => (
                  <li key={feature}>✓ {feature}</li>
                ))}
              </ul>
            </article>
          ))}
        </div>
      </section>

      <section className="lp-cta">
        <h2>Ready to automate your disclosures?</h2>
        <p>Join hundreds of accounting firms saving hours on compliance every week.</p>
        <div className="row" style={{ justifyContent: "center" }}>
          <button onClick={onStart} className="secondary">Start your free analysis</button>
          <button onClick={onTryMvp}>Schedule a demo</button>
        </div>
      </section>

      <footer className="lp-footer">
        <div className="lp-footer-grid">
          <div>
            <div className="lp-brand"><span className="bolt">⚡</span> Sparkz</div>
            <p className="small">The intelligent layer for modern financial compliance.</p>
          </div>
          <div>
            <strong>Product</strong>
            <p className="small">AI Extraction<br />Frameworks<br />Reporting<br />Pricing</p>
          </div>
          <div>
            <strong>Company</strong>
            <p className="small">About Us<br />Blog<br />Careers<br />Contact</p>
          </div>
          <div>
            <strong>Legal</strong>
            <p className="small">Privacy<br />Terms<br />Security</p>
          </div>
        </div>
      </footer>
    </main>
  );
}
