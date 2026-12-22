import { Hero } from "../sections/Hero";
import { HowItWorks } from "../sections/HowItWorks";
import { MarketMarks } from "../sections/MarketMarks";
import { Nav, type NavLink } from "../sections/Nav";
import { Problem } from "../sections/Problem";

const LINKS: NavLink[] = [
  { id: "how", label: "How it works" },
  { id: "market", label: "Market marks" },
];

export function Landing() {
  return (
    <>
      <a className="skip-link" href="#main">Skip to content</a>
      <Nav links={LINKS} />
      <main id="main">
        <Hero />
        <Problem />
        <HowItWorks />
        <MarketMarks />
      </main>
    </>
  );
}
