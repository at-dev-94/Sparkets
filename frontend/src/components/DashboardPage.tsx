interface DashboardPageProps {
  onNewAnalysis: () => void;
  onViewHistory: () => void;
}

export function DashboardPage({ onNewAnalysis, onViewHistory }: DashboardPageProps) {
  return (
    <main className="container">
      <section className="card">
        <div className="split">
          <div>
            <h2>Good morning, Alex</h2>
            <p className="small">Overview of your accounting disclosures and compliance status.</p>
          </div>
          <button onClick={onNewAnalysis}>+ New Disclosure Check</button>
        </div>
        <div className="stats">
          <div className="stat"><h4>Total Analyses</h4><p>1,284</p></div>
          <div className="stat"><h4>Credits Remaining</h4><p>450 / 1,000</p></div>
        </div>
      </section>

      <section className="card">
        <div className="split">
          <h3>Recent Analyses</h3>
          <button className="secondary" onClick={onViewHistory}>View all</button>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>Company Name</th><th>Framework</th><th>Date</th><th>Status</th><th>Action</th></tr>
            </thead>
            <tbody>
              <tr><td>Velvet Labs Ltd</td><td>IFRS</td><td>Oct 24, 2023</td><td>Completed</td><td>...</td></tr>
              <tr><td>Atlas Global Corp</td><td>FRS 102</td><td>Oct 23, 2023</td><td>Processing</td><td>...</td></tr>
              <tr><td>Pulse Ventures</td><td>IFRS</td><td>Oct 22, 2023</td><td>Completed</td><td>...</td></tr>
              <tr><td>Echo Trading Group</td><td>FRS 102</td><td>Oct 20, 2023</td><td>Completed</td><td>...</td></tr>
            </tbody>
          </table>
        </div>
      </section>
    </main>
  );
}
