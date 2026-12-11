import { useRef, useState } from "react";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import { TextPlugin } from "gsap/TextPlugin";
import { useGSAP } from "@gsap/react";
import type { SessionInfo } from "../api";
import { GoogleLogo, MESSAGES } from "./SignIn";
import "./landing.css";
import ThemeToggle from "../components/ThemeToggle";
import PasswordForm from "../components/PasswordForm";

gsap.registerPlugin(ScrollTrigger, TextPlugin, useGSAP);

const HEADLINE = "Email the right carriers at any port, from your own Gmail.";

const CARRIERS = [
  { name: "ABC Trucking", email: "dispatch@abctrucking.com", port: "Houston", service: "General" },
  { name: "Gulf Freight", email: "loads@gulffreight.com", port: "Houston", service: "Hazmat" },
  { name: "Lone Star Haul", email: "ops@lonestarhaul.com", port: "Houston", service: "General" },
  { name: "Bayou Drayage", email: "book@bayoudrayage.com", port: "Houston", service: "Overweight" },
  { name: "Coastal Carriers", email: "team@coastalcarriers.com", port: "Savannah", service: "General" },
];

const STEPS = [
  { title: "Upload your carrier list", text: "Drop in the Excel or CSV you already keep: port, service, email, name. Duplicates are merged and you can undo any change." },
  { title: "Pick the port and the load", text: "Choose a port and the services you need, then fill in the shipment once: equipment, commodity, weight, ready date." },
  { title: "Every carrier gets a personal email", text: "Each email is written to that carrier by name, with your signature, your attachments and an unsubscribe link." },
  { title: "Sent from your Gmail, one by one", text: "Emails leave your own mailbox at a natural pace, land in your Sent folder, and replies come straight back to you." },
];

const FEATURES = [
  { icon: "✉", title: "Your own Gmail", text: "No new sending domain to warm up. Carriers see your name and reply to your inbox." },
  { icon: "⚖", title: "Built-in compliance", text: "Unsubscribe link, your mailing address and one-click unsubscribe headers on every email." },
  { icon: "↺", title: "Bounce clean-up", text: "Addresses that fail or bounce come off your list on their own, so your mailbox stays healthy." },
  { icon: "⏱", title: "Safe daily limits", text: "Pick how many emails a day and how fast. Long sends keep going after you close the page." },
  { icon: "☰", title: "Templates that fill themselves", text: "Hot load, rate request, intro, follow-up. Fields you type once are reused next time." },
  { icon: "👥", title: "Made for teams", text: "Invite your dispatchers. Everyone keeps their own lists and history; you manage one bill." },
];

const FAQ = [
  ["Does it send from my own email address?", "Yes. You connect your Gmail or Google Workspace account and every email goes out from it. Copies appear in your Sent folder and replies come to your inbox."],
  ["Will this land my mailbox in spam?", "It sends one email at a time with a pause between each, keeps to a daily limit you choose, removes bounced addresses and adds unsubscribe links. Those are the things mailbox providers look for."],
  ["How many emails can I send?", "Free: 50 a day. Pro: up to 2,000 a day per person. Gmail itself allows about 500 a day for personal accounts and 2,000 for Google Workspace."],
  ["Can my whole team use it?", "Yes. On Pro, the owner invites teammates by email. Each person connects their own Gmail and keeps their own carrier list and history."],
  ["Can I cancel any time?", "Yes. Cancel from Team & billing; you keep Pro until the end of the period you paid for. You can also download all your data or delete your account in Settings."],
];

export default function Landing({ session, error }: { session: SessionInfo; error: string }) {
  const [showPw, setShowPw] = useState(false);
  const root = useRef<HTMLDivElement>(null);

  useGSAP(
    () => {
      const mm = gsap.matchMedia();
      mm.add(
        {
          desktop: "(min-width: 900px) and (prefers-reduced-motion: no-preference)",
          mobile: "(max-width: 899px) and (prefers-reduced-motion: no-preference)",
        },
        (ctx) => {
          const { desktop } = ctx.conditions as { desktop: boolean; mobile: boolean };

          // ---- hero: entrance, then a looping "send in progress" demo
          gsap.timeline({ defaults: { ease: "power3.out" } })
            .from(".lp-hero .lp-eyebrow", { y: 16, autoAlpha: 0, duration: 0.5 })
            .from(".lp-hero h1 .w", { y: 40, autoAlpha: 0, stagger: 0.05, duration: 0.7 }, "-=0.2")
            .from(".lp-hero .lp-sub, .lp-hero .lp-cta-row, .lp-hero .lp-fine", { y: 20, autoAlpha: 0, stagger: 0.1, duration: 0.6 }, "-=0.4")
            .from(".lp-live", { x: 60, rotationY: -12, autoAlpha: 0, duration: 1 }, "-=0.8");

          const statuses = gsap.utils.toArray<HTMLElement>(".lp-live .st");
          const live = gsap.timeline({ repeat: -1, repeatDelay: 1.5, delay: 1.2 });
          live
            .set(statuses, { text: "Queued", backgroundColor: "#f0ece4", color: "#6b665c" })
            .set(".lp-live .count", { text: "0 of 5 sent" })
            .set(".lp-live .lp-prog i", { scaleX: 0 })
            .set(".lp-live .fly", { autoAlpha: 0, x: 0, y: 0 });
          statuses.forEach((st, i) => {
            live
              .to(st, { text: "Sending…", backgroundColor: "#faede6", color: "#b4532f", duration: 0.25 }, "+=0.35")
              .to(".lp-live .fly", { autoAlpha: 1, duration: 0.01 })
              .fromTo(".lp-live .fly", { x: 0, y: 0, scale: 1 }, { x: 140, y: -70, scale: 0.4, autoAlpha: 0, duration: 0.6, ease: "power2.in" })
              .to(st, { text: "Sent ✓", backgroundColor: "#e5f5ec", color: "#1c7c46", duration: 0.25 }, "<0.3")
              .to(".lp-live .count", { text: `${i + 1} of 5 sent`, duration: 0.01 }, "<")
              .to(".lp-live .lp-prog i", { scaleX: (i + 1) / 5, duration: 0.4, ease: "power1.out" }, "<");
          });

          // ---- how it works
          if (desktop) {
            const scenes = gsap.utils.toArray<HTMLElement>(".lp-scene");
            const steps = gsap.utils.toArray<HTMLElement>(".lp-step");
            gsap.set(scenes.slice(1), { autoAlpha: 0 });
            gsap.set(steps, { opacity: 0.35 });
            gsap.set(steps[0], { opacity: 1 });
            gsap.set(".lp-how .lp-track i", { scaleY: 0.25 });
            const cards = gsap.utils.toArray<HTMLElement>(".s3 .mail");
            gsap.set(cards, { xPercent: -50, x: 0, y: 0, rotation: 0 });

            const tl = gsap.timeline({
              defaults: { ease: "power2.out" },
              scrollTrigger: {
                trigger: ".lp-how",
                start: "top top",
                end: "+=3600",
                pin: true,
                scrub: 0.6,
                snap: { snapTo: "labels", duration: { min: 0.2, max: 0.7 }, delay: 0.15, ease: "power1.inOut", directional: false, inertia: false },
              },
            });
            const next = (i: number) =>
              tl.to(scenes[i - 1], { autoAlpha: 0, y: -30, duration: 0.5 })
                .to(steps[i - 1], { opacity: 0.35, duration: 0.3 }, "<")
                .to(steps[i], { opacity: 1, duration: 0.3 }, "<")
                .to(".lp-how .lp-track i", { scaleY: (i + 1) / 4, duration: 0.5 }, "<")
                .fromTo(scenes[i], { autoAlpha: 0, y: 30 }, { autoAlpha: 1, y: 0, duration: 0.5 }, "<0.15");

            // 1. upload
            tl.addLabel("start")
              .from(".s1 .file", { y: -50, autoAlpha: 0, rotation: -6, duration: 0.6 })
              .from(".s1 .sheet .r", { x: -24, autoAlpha: 0, stagger: 0.12, duration: 0.4 })
              .from(".s1 .badge", { scale: 0.6, autoAlpha: 0, duration: 0.35, ease: "back.out(2)" })
              .addLabel("s1");
            // 2. pick port and load
            next(1);
            tl.fromTo(".s2 .search b", { text: "" }, { text: "Houston", duration: 0.5, ease: "none" })
              .to(".s2 .chip.on", { backgroundColor: "#b4532f", color: "#fff", borderColor: "#b4532f", duration: 0.25 });
            gsap.utils.toArray<HTMLElement>(".s2 [data-type]").forEach((el) => {
              tl.fromTo(el, { text: "" }, { text: el.dataset.type!, duration: 0.35, ease: "none" });
            });
            tl.addLabel("s2");
            // 3. personal emails fan out
            next(2);
            tl.to(cards, {
              x: (i) => (i - 1) * 190,
              y: (i) => (i === 1 ? -10 : 18),
              rotation: (i) => (i - 1) * 5,
              duration: 0.8,
              stagger: 0.05,
            }).from(".s3 .hl", { backgroundColor: "rgba(255,214,102,0)", stagger: 0.1, duration: 0.4 }, "-=0.3")
              .addLabel("s3");
            // 4. sending from Gmail
            next(3);
            tl.from(".s4 .lp-prog i", { scaleX: 0, duration: 1, ease: "none" })
              .from(".s4 .r", { autoAlpha: 0.25, stagger: 0.2, duration: 0.2 }, "<")
              .from(".s4 .r .ok", { scale: 0, stagger: 0.2, duration: 0.2, ease: "back.out(3)" }, "<")
              .from(".s4 .sentbox", { y: 20, autoAlpha: 0, duration: 0.4 })
              .addLabel("s4")
              .to({}, { duration: 0.4 });
          } else {
            ScrollTrigger.batch(".lp-scene", {
              start: "top 85%",
              onEnter: (els) => gsap.from(els, { y: 40, autoAlpha: 0, stagger: 0.12, duration: 0.6, ease: "power2.out" }),
              once: true,
            });
          }

          // ---- spreadsheet format: the required / optional tags pop in once the tables are on screen
          gsap.from(".lp-fmt .tag", {
            scale: 0, autoAlpha: 0, stagger: 0.08, duration: 0.4, ease: "back.out(3)",
            scrollTrigger: { trigger: ".lp-fmt-grid", start: "top 70%", once: true },
          });
          gsap.fromTo(".lp-fmt .xl .req", { backgroundColor: "rgba(217,119,87,0)" },
            { backgroundColor: "rgba(217,119,87,0.14)", duration: 0.6, delay: 0.5,
              scrollTrigger: { trigger: ".lp-fmt-grid", start: "top 70%", once: true } });

          // ---- feature cards, pricing, FAQ: rise in as they scroll into view
          ScrollTrigger.batch(".lp-rise", {
            start: "top 88%",
            onEnter: (els) => gsap.from(els, { y: 36, autoAlpha: 0, stagger: 0.08, duration: 0.6, ease: "power2.out" }),
            once: true,
          });
        },
      );
    },
    { scope: root },
  );

  return (
    <div className="lp" ref={root}>
      <nav className="lp-nav">
        <div className="lp-wrap lp-nav-in">
          <a className="lp-logo" href="#top">{session.product_name}</a>
          <div className="lp-links">
            <a href="#how">How it works</a>
            <a href="#format">Your spreadsheet</a>
            <a href="#features">Features</a>
            {session.plans.length > 0 && <a href="#pricing">Pricing</a>}
            <a href="#faq">FAQ</a>
            <ThemeToggle className="lp-theme" />
            <a className="lp-btn ghost" href="/auth/login">Sign in</a>
          </div>
        </div>
      </nav>

      <header className="lp-hero" id="top">
        <div className="lp-wrap lp-hero-in">
          <div className="lp-hero-text">
            <div className="lp-eyebrow">For freight brokers and forwarders</div>
            <h1>
              {HEADLINE.split(" ").map((w, i) => (
                <span className="w" key={i}>{w} </span>
              ))}
            </h1>
            <p className="lp-sub">
              Keep your carriers by port and service. Fill in a load once, and every carrier that serves it gets a personal email from you, sent
              safely from your own mailbox.
            </p>
            {error && <div className="notice err">{MESSAGES[error] || "Sign-in failed. Please try again."}</div>}
            <div className="lp-cta-row">
              <a className="gbtn" href="/auth/login"><GoogleLogo /> Start free with Google</a>
              <a className="lp-btn light" href="#how">See how it works</a>
            </div>
            {session.password_login && (
              <div className="lp-pw">
                {!showPw ? (
                  <button type="button" className="linkbtn" onClick={() => setShowPw(true)}>Or use email and password</button>
                ) : (
                  <div className="card" style={{ maxWidth: 420 }}><PasswordForm startWith="signup" /></div>
                )}
              </div>
            )}
            <p className="lp-fine">Free plan, no card needed. By signing in you agree to the <a href="/terms">Terms</a> and <a href="/privacy">Privacy Policy</a>.</p>
            {session.dev_login && <div className="notice warn">Test mode: sign-in does not use Google (DEV_LOGIN is on).</div>}
          </div>

          <div className="lp-live" aria-hidden="true">
            <div className="lp-win-bar"><i /><i /><i /><span>Hot load · Port of Houston</span></div>
            <div className="lp-live-body">
              <div className="lp-live-top">
                <b className="count">3 of 5 sent</b>
                <span className="lp-pill">From you@yourcompany.com</span>
              </div>
              <div className="lp-prog"><i style={{ transform: "scaleX(.6)" }} /></div>
              {CARRIERS.map((c, i) => (
                <div className="row" key={c.email}>
                  <div><b>{c.name}</b><small>{c.email}</small></div>
                  <span className="st" style={i < 3 ? { background: "#e5f5ec", color: "#1c7c46" } : undefined}>{i < 3 ? "Sent ✓" : "Queued"}</span>
                </div>
              ))}
              <span className="fly">✉</span>
            </div>
          </div>
        </div>
      </header>

      <section className="lp-how" id="how">
        <div className="lp-wrap lp-how-in">
          <div className="lp-how-left">
            <div className="lp-eyebrow dark">How it works</div>
            <h2>From spreadsheet to sent in four steps</h2>
            <div className="lp-steps">
              <div className="lp-track"><i /></div>
              {STEPS.map((s, i) => (
                <div className="lp-step" key={s.title}>
                  <span className="n">{i + 1}</span>
                  <div><h3>{s.title}</h3><p>{s.text}</p></div>
                </div>
              ))}
            </div>
          </div>

          <div className="lp-stage" aria-hidden="true">
            <Scene n={1}>
              <div className="file">📄 carriers.xlsx</div>
              <div className="sheet">
                <div className="r h"><span>Port</span><span>Service</span><span>Email</span><span>Name</span></div>
                {CARRIERS.map((c) => (
                  <div className="r" key={c.email}><span>{c.port}</span><span>{c.service}</span><span>{c.email}</span><span>{c.name}</span></div>
                ))}
              </div>
              <div className="badge">✓ 5 carriers · 2 ports added</div>
            </Scene>

            <Scene n={2}>
              <label className="lbl">Port</label>
              <div className="search">🔍 <b>Houston</b><span className="caret" /></div>
              <label className="lbl">Services at this port</label>
              <div className="chips">
                <span className="chip on">General · 2</span><span className="chip">Hazmat · 1</span><span className="chip">Overweight · 1</span>
              </div>
              <label className="lbl">Shipment details</label>
              <div className="fields">
                {[["Equipment", "40' HC"], ["Commodity", "Auto parts"], ["Weight", "38,000 lb"], ["Ready", "Monday 8 AM"]].map(([k, v]) => (
                  <div className="f" key={k}><small>{k}</small><span data-type={v}>{v}</span></div>
                ))}
              </div>
            </Scene>

            <Scene n={3}>
              <div className="mails">
                {CARRIERS.slice(0, 3).map((c) => (
                  <div className="mail" key={c.email}>
                    <small>To: {c.email}</small>
                    <b>Hot load: Houston, 40' HC, ready Monday</b>
                    <p>Hi <span className="hl">{c.name}</span>,</p>
                    <p>We have a 40' HC of auto parts, 38,000 lb, ready Monday 8 AM. Can you cover it?</p>
                    <div className="sig">Joe · Truck Co</div>
                    <div className="foot">Unsubscribe · Truck Co, 9 Dock St, Houston</div>
                  </div>
                ))}
              </div>
            </Scene>

            <Scene n={4}>
              <div className="sendhead"><b>Sending from you@yourcompany.com</b><small>4 seconds between emails</small></div>
              <div className="lp-prog"><i /></div>
              {CARRIERS.slice(0, 4).map((c) => (
                <div className="r" key={c.email}><span className="ok">✓</span><span>{c.name}</span><small>{c.email}</small></div>
              ))}
              <div className="sentbox">📨 All 4 are in your Gmail <b>Sent</b> folder. Replies come to your inbox.</div>
            </Scene>
          </div>
        </div>
      </section>

      <section className="lp-section lp-fmt" id="format">
        <div className="lp-wrap">
          <div className="lp-eyebrow dark center">Before you start</div>
          <h2 className="center">Use the spreadsheet you already have</h2>
          <p className="lp-lead center">
            Upload an Excel (.xlsx) or CSV file up to 10 MB. Either of these two layouts works, and you see exactly what was found before
            anything is saved.
          </p>

          <div className="lp-fmt-grid">
            <div className="lp-fmt-card lp-rise">
              <h3>Layout 1 · A simple list</h3>
              <p>One row per carrier and service. Only the email column is required.</p>
              <div className="xl">
                <div className="xl-row xl-head">
                  <span>Port <i className="tag opt">optional</i></span>
                  <span>Service <i className="tag opt">optional</i></span>
                  <span className="req">Email <i className="tag must">required</i></span>
                  <span>Name <i className="tag opt">optional</i></span>
                </div>
                {[["Savannah, GA", "Hazmat", "dispatch@abctrucking.com", "ABC Trucking"],
                  ["Savannah, GA", "Overweight", "dispatch@abctrucking.com", "ABC Trucking"],
                  ["Port of Houston", "General", "loads@gulffreight.com; ops@gulffreight.com", "Gulf Freight"],
                  ["Charleston, SC", "", "Lone Star Haul <ops@lonestarhaul.com>", ""]].map((r, i) => (
                  <div className="xl-row" key={i}>{r.map((c, j) => <span key={j} className={j === 2 ? "req" : ""}>{c || <em>empty</em>}</span>)}</div>
                ))}
              </div>
              <p className="lp-small">Header names can vary: <b>Port</b> can be Location, City, Terminal or Market; <b>Service</b> can be Type or
                Category; <b>Name</b> can be Carrier, Company or Contact.</p>
            </div>

            <div className="lp-fmt-card lp-rise">
              <h3>Layout 2 · One sheet per port</h3>
              <p>The sheet name is the port. Each column is a service, and each cell holds one or more emails.</p>
              <div className="xl">
                <div className="xl-row xl-head three">
                  <span>Hazmat</span><span>Overweight</span><span>Reefer</span>
                </div>
                {[["dispatch@abctrucking.com", "dispatch@abctrucking.com", "cold@polarhaul.com"],
                  ["loads@gulffreight.com", "heavy@bigrig.com", ""],
                  ["", "ops@lonestarhaul.com", ""]].map((r, i) => (
                  <div className="xl-row three" key={i}>{r.map((c, j) => <span key={j}>{c || <em>empty</em>}</span>)}</div>
                ))}
                <div className="xl-tabs"><span className="on">Savannah, GA</span><span>Houston</span><span>Charleston, SC</span></div>
              </div>
              <p className="lp-small">Hidden sheets are skipped. "Port of Savannah" is read as Savannah.</p>
            </div>
          </div>

          <ul className="lp-rules">
            {[["Several emails in one cell", "Separate them with commas, semicolons or new lines."],
              ["Names next to emails", "“ABC Trucking <dispatch@abc.com>” fills in the carrier name for you."],
              ["No service column?", "Those carriers go under General."],
              ["No port column?", "Type the port when you upload, and it is used for every row."],
              ["Duplicates", "The same email at the same port and service is kept once."],
              ["Nothing is lost", "You check the result before saving, and Undo puts the old list back."]].map(([t, d]) => (
              <li className="lp-rise" key={t}><b>{t}</b><span>{d}</span></li>
            ))}
          </ul>
          <p className="center"><a className="lp-btn" href="/example-carrier-list.csv" download>Download an example file (CSV)</a></p>
        </div>
      </section>

      <section className="lp-section" id="features">
        <div className="lp-wrap">
          <div className="lp-eyebrow dark center">Why brokers use it</div>
          <h2 className="center">Everything you did by hand, done safely</h2>
          <div className="lp-grid">
            {FEATURES.map((f) => (
              <div className="lp-card lp-rise" key={f.title}>
                <div className="ic">{f.icon}</div>
                <h3>{f.title}</h3>
                <p>{f.text}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {session.plans.length > 0 && (
        <section className="lp-section alt" id="pricing">
          <div className="lp-wrap">
            <div className="lp-eyebrow dark center">Pricing</div>
            <h2 className="center">Start free. Upgrade when your team does.</h2>
            <div className="lp-prices">
              {session.plans.map((p) => (
                <div className={"lp-price lp-rise" + (p.plan === "pro" ? " best" : "")} key={p.plan}>
                  {p.plan === "pro" && <span className="ribbon">Best for teams</span>}
                  <h3>{p.name}</h3>
                  <div><span className="amt">{p.price}</span> <span className="per">{p.per}</span></div>
                  <ul>{p.points.map((x) => <li key={x}>{x}</li>)}</ul>
                  <a className={p.plan === "pro" ? "lp-btn primary" : "lp-btn"} href="/auth/login">
                    {p.plan === "pro" ? "Start free trial" : "Start free"}
                  </a>
                </div>
              ))}
            </div>
          </div>
        </section>
      )}

      <section className="lp-section" id="faq">
        <div className="lp-wrap lp-narrow">
          <h2 className="center">Questions</h2>
          {FAQ.map(([q, a]) => (
            <details className="lp-faq lp-rise" key={q}>
              <summary>{q}</summary>
              <p>{a}</p>
            </details>
          ))}
        </div>
      </section>

      <section className="lp-final">
        <div className="lp-wrap lp-narrow center">
          <h2>Your next load is waiting for a carrier.</h2>
          <p>Set up in five minutes with the carrier list you already have.</p>
          <a className="gbtn" href="/auth/login"><GoogleLogo /> Start free with Google</a>
        </div>
      </section>

      <footer className="lp-foot">
        <a href="/terms">Terms</a> · <a href="/privacy">Privacy</a>
        {session.support_email && <> · <a href={"mailto:" + session.support_email}>{session.support_email}</a></>}
      </footer>
    </div>
  );
}

function Scene({ n, children }: { n: number; children: React.ReactNode }) {
  const s = STEPS[n - 1];
  return (
    <div className={`lp-scene s${n}`}>
      <div className="lp-scene-cap"><span className="n">{n}</span><div><h3>{s.title}</h3><p>{s.text}</p></div></div>
      <div className="lp-panel">{children}</div>
    </div>
  );
}
