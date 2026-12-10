import { EngineeringCredibilitySection, LandingFooter } from "../components/landing/EngineeringAndFooter";
import {
  HeroSection,
  IndiaLanguagesSection,
  InteractiveSignalDemo,
  LandingHeader,
  OpportunityRadarSection,
  ReliabilityProofSection,
  ServiceDeskShowcase,
} from "../components/landing/LandingSections";
import { LiveDemoSection } from "../components/landing/LiveDemoSection";

interface LandingPageProps {
  onNavigate: (path: string) => void;
}

export function LandingPage({ onNavigate }: LandingPageProps) {
  function openApp(threadId?: string) {
    if (threadId) {
      onNavigate(`/app?thread=${encodeURIComponent(threadId)}`);
    } else {
      onNavigate("/app");
    }
  }

  return (
    <div className="landing-page">
      <LandingHeader onOpenApp={() => openApp()} />
      <main>
        <HeroSection onOpenApp={() => openApp()} />
        <InteractiveSignalDemo />
        <IndiaLanguagesSection />
        <ServiceDeskShowcase onOpenApp={() => openApp()} />
        <ReliabilityProofSection />
        <OpportunityRadarSection />
        <LiveDemoSection onOpenThreadInApp={(tid) => openApp(tid)} />
        <EngineeringCredibilitySection />
      </main>
      <LandingFooter onOpenApp={() => openApp()} />
    </div>
  );
}
