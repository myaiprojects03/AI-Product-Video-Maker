import { Link } from "react-router-dom";

export function LogoMark({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="9" fill="#277a53" />
      <path d="M12 9.5v13l11-6.5z" fill="#fff" />
    </svg>
  );
}

export function Logo({ to = "/" }: { to?: string }) {
  return (
    <Link to={to} className="logo" aria-label="Product Video Maker, home">
      <LogoMark />
      <span>Product Video Maker</span>
    </Link>
  );
}
