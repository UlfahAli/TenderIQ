import React, { useEffect, useState } from "react";
import { ArrowRight, CheckCircle2, ClipboardCheck, Compass, FileSearch, MessageSquare, ShieldCheck, Users } from "lucide-react";
import { api, getDemoConfig } from "./api";
import "./landing.css";

const services = [
  { icon: FileSearch, title: "Submit", text: "Upload your tender pack and choose the level of assessment that suits your case." },
  { icon: ClipboardCheck, title: "Assess", text: "Review requirements, deadlines and risks with findings linked to the tender documents." },
  { icon: MessageSquare, title: "Decide", text: "Talk to your relationship manager and download the approved assessment to inform your bid decision." },
];

const benefits = [
  { icon: FileSearch, title: "Source-linked findings", text: "See where a requirement or deadline came from so you can check it in context." },
  { icon: ShieldCheck, title: "Always reviewed", text: "Two independent reviewers must approve the report before it can be released." },
  { icon: Users, title: "Built for teams", text: "Follow your cases, expected delivery dates and messages in one workspace." },
];

const steps = ["Upload the tender pack", "An analyst reviews the documents", "Two reviewers approve the findings", "Download your assessment"];

export default function Home() {
  const [access, setAccess] = useState({ signedIn: false, demo: false });

  useEffect(() => {
    let active = true;
    const token = sessionStorage.getItem("bidgenuis-token");
    const identity = token ? api("/me", { token }).then(() => true, () => false) : Promise.resolve(false);
    const demo = getDemoConfig().then(config => config.enabled, () => false);
    Promise.all([identity, demo]).then(([signedIn, demo]) => {
      if (active) setAccess({ signedIn, demo });
    });
    return () => { active = false; };
  }, []);

  const destination = access.signedIn || access.demo ? "/dashboard" : "/auth";
  const action = access.signedIn ? "Go to dashboard" : access.demo ? "Open demo workspace" : "Log in";
  const cta = <a className="landing-button" href={destination}>{action}</a>;

  return (
    <div className="tender-landing min-h-screen bg-background">
      <header className="border-b">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-6">
          <a href="/" className="flex items-center gap-2">
            <span className="flex h-8 w-8 items-center justify-center rounded-md bg-primary text-primary-foreground"><Compass className="h-4 w-4" /></span>
            <span className="text-lg font-semibold tracking-tight">TenderIQ</span>
          </a>
          <nav aria-label="Main navigation" className="flex items-center gap-3 text-sm sm:gap-6">
            <a href="#services" className="hidden text-muted-foreground hover:text-foreground sm:inline">Services</a>
            <a href="#how" className="hidden text-muted-foreground hover:text-foreground sm:inline">How it works</a>
            {cta}
          </nav>
        </div>
      </header>

      <main>
        <section className="bg-linear-to-b from-accent/60 to-background">
          <div className="mx-auto max-w-6xl px-6 py-16 text-center sm:py-24">
            <p className="mx-auto mb-4 inline-flex rounded-full border bg-background px-3 py-1 text-xs font-medium text-primary">Human-reviewed tender intelligence</p>
            <h1 className="mx-auto max-w-3xl text-4xl font-semibold leading-tight tracking-tight sm:text-5xl">
              Make informed decisions about your next tender
            </h1>
            <p className="mx-auto mt-6 max-w-2xl text-lg text-muted-foreground">
              TenderIQ helps bid teams understand what a tender requires, flag risks and decide whether to pursue it.
            </p>
            <div className="mt-10 flex flex-wrap justify-center gap-3">
              <a className="landing-button large" href={destination}>{action} <ArrowRight className="h-4 w-4" /></a>
              <a className="landing-button outline large" href="#how">See how it works</a>
            </div>
          </div>
        </section>

        <section id="services" className="mx-auto max-w-6xl px-6 py-20">
          <h2 className="text-center text-3xl font-semibold tracking-tight">Three ways we help</h2>
          <div className="mt-12 grid gap-6 md:grid-cols-3">
            {services.map((s) => (
              <div key={s.title} className="rounded-lg border bg-card p-6">
                <s.icon className="h-6 w-6 text-primary" />
                <h3 className="mt-4 text-lg font-semibold">{s.title}</h3>
                <p className="mt-2 text-sm text-muted-foreground">{s.text}</p>
              </div>
            ))}
          </div>
        </section>

        <section id="how" className="bg-muted/50">
          <div className="mx-auto max-w-6xl px-6 py-20">
            <h2 className="text-center text-3xl font-semibold tracking-tight">How it works</h2>
            <ol className="mt-12 grid gap-6 md:grid-cols-4">
              {steps.map((s, i) => (
                <li key={s} className="rounded-lg border bg-card p-6">
                  <span className="flex h-8 w-8 items-center justify-center rounded-full bg-primary text-sm font-semibold text-primary-foreground">{i + 1}</span>
                  <p className="mt-4 font-medium">{s}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section className="mx-auto max-w-6xl px-6 py-20">
          <div className="grid gap-10 md:grid-cols-3">
            {benefits.map((b) => (
              <div key={b.title}>
                <b.icon className="h-6 w-6 text-primary" />
                <h3 className="mt-3 font-semibold">{b.title}</h3>
                <p className="mt-2 text-sm text-muted-foreground">{b.text}</p>
              </div>
            ))}
          </div>
        </section>

        <section className="mx-auto max-w-6xl px-6 pb-24">
          <div className="rounded-xl bg-primary px-8 py-14 text-center text-primary-foreground">
            <h2 className="text-3xl font-semibold tracking-tight">Ready to assess your next tender?</h2>
            <ul className="mx-auto mt-6 flex max-w-xl flex-wrap justify-center gap-x-6 gap-y-2 text-sm opacity-90">
              {["Evidence linked to sources", "Two independent reviewers", "One shared dashboard"].map((t) => (
                <li key={t} className="flex items-center gap-1.5"><CheckCircle2 className="h-4 w-4" />{t}</li>
              ))}
            </ul>
            <a className="landing-button light large mt-8" href={destination}>{action}</a>
          </div>
        </section>
      </main>

      <footer className="border-t">
        <div className="mx-auto max-w-6xl px-6 py-8 text-sm text-muted-foreground">© {new Date().getFullYear()} TenderIQ</div>
      </footer>
    </div>
  );
}
