export function BillingPage() {
  return (
    <main className="container">
      <section className="card">
        <div className="split">
          <div>
            <h2>Alex Thompson</h2>
            <p className="small">alex.thompson@example.com</p>
          </div>
          <div className="row">
            <button className="secondary">Edit Profile</button>
            <button>Log out</button>
          </div>
        </div>
      </section>

      <section className="card">
        <div className="split"><h3>Subscription Overview</h3><span className="pill">Builder Plan</span></div>
        <div className="grid" style={{ marginTop: 10 }}>
          <div className="stat"><h4>Monthly Billing</h4><p>£100.00</p><span className="small">Next billing date: Oct 12, 2023</span></div>
          <div className="stat"><h4>Usage Limit</h4><p>18 / 25</p><span className="small">7 uses remaining until renewal</span></div>
        </div>
      </section>

      <section className="card">
        <h3>Billing History</h3>
        <div className="table-wrap" style={{ marginTop: 12 }}>
          <table>
            <thead><tr><th>Date</th><th>Amount</th><th>Status</th><th>Invoice</th></tr></thead>
            <tbody>
              <tr><td>Sep 12, 2023</td><td>£100.00</td><td><span className="badge full">Paid</span></td><td>PDF</td></tr>
              <tr><td>Aug 12, 2023</td><td>£100.00</td><td><span className="badge full">Paid</span></td><td>PDF</td></tr>
              <tr><td>Jul 12, 2023</td><td>£100.00</td><td><span className="badge full">Paid</span></td><td>PDF</td></tr>
            </tbody>
          </table>
        </div>
      </section>
    </main>
  );
}
