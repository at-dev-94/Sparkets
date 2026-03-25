interface AuthPageProps {
  onBack: () => void;
  onSuccess: () => void;
}

export function AuthPage({ onBack, onSuccess }: AuthPageProps) {
  return (
    <main className="auth-wrap">
      <section className="auth-layout">
        <div className="auth-left">
          <h2>Automated Compliance made simple.</h2>
          <p>Stay ahead of regulatory changes with AI-driven monitoring and reporting tools.</p>
        </div>
        <div className="auth-panel">
          <h3>Get Started</h3>
          <p className="small">Sign in to access your Sparkz workspace.</p>
          <label htmlFor="email">Email Address</label>
          <input id="email" placeholder="name@company.com" />
          <label htmlFor="password">Password</label>
          <input id="password" type="password" placeholder="Enter your password" />
          <button onClick={onSuccess}>Sign In to Dashboard</button>
          <button className="secondary" onClick={onBack}>Back</button>
        </div>
      </section>
    </main>
  );
}
