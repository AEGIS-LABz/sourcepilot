import Image from "next/image";

/** One optical mark for the header, footer, sign-in and exported brand assets. */
export function BrandMark({ size = 32, className = "" }: { size?: number; className?: string }) {
  return <Image src="/brand/supply-links.svg" width={size} height={size} alt="" className={`sp-brand-mark ${className}`} unoptimized />;
}

export function BrandLogo({ size = 32, inverse = false }: { size?: number; inverse?: boolean }) {
  return <span className={`sp-brand-lockup${inverse ? " sp-brand-lockup--inverse" : ""}`} data-brand="supply-links">
    <BrandMark size={size} />
    <span className="sp-brand-wordmark">Source<span>Pilot</span></span>
  </span>;
}
