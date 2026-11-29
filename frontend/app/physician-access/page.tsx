import Link from "next/link";
import { PhysicianInvitationForm, PhysicianOnboarding } from "../../components/physician-onboarding";

// The operator form depends on the runtime hosting mode.
export const dynamic = "force-dynamic";

export default function PhysicianAccessPage() {
  return <main className="auth-layout"><section className="auth-aside"><Link className="brand" href="/"><span className="brand-mark">✳</span> rpm / platform</Link><div className="auth-aside-content"><p className="eyebrow light">YOUR PHYSICIAN WORKSPACE</p><h1>A clear view.<br/><em>A connected team.</em></h1><p>Review shared readings, sleep records and meal photos. Keep patient context and conversations in one place.</p><div className="aside-detail"><p>Invitation-based access.<br/>Authenticator protection.<br/>Patient-controlled connections.</p></div></div><p className="aside-bottom">Demo with synthetic data. Not for medical use.</p></section><section className="auth-main"><div className="auth-content"><Link className="back-link" href="/">← Back to home</Link><p className="eyebrow">PHYSICIAN ACCOUNT SETUP</p><h1>Create your<br/><em>workspace.</em></h1><PhysicianOnboarding />{process.env.HOSTED_DEMO !== "true" && <details className="operator-setup"><summary>Local demo administrator: create an invitation</summary><PhysicianInvitationForm trustedOperator /></details>}<p className="auth-disclaimer">Demo with synthetic data. Not for medical use.</p></div></section></main>;
}
