import { useId, type FC } from "react";
import { getBaseAsset } from "../utils/symbols";

type CoinIconProps = {
  symbol: string;
  size?: number;
};

/**
 * Bilinen 12 kripto para için çevrimdışı çalışan satır içi SVG logoları.
 * Bilinmeyen sembollerde harf rozeti gösterir; harici ağ bağlantısı gerektirmez.
 */
export const CoinIcon: FC<CoinIconProps> = ({ symbol, size = 28 }) => {
  const solGradId = useId();
  const base = getBaseAsset(symbol).toUpperCase();
  const common = {
    width: size,
    height: size,
    viewBox: "0 0 32 32",
    className: "coin-icon",
    "aria-hidden": true as const,
  };

  switch (base) {
    case "BTC":
      return (
        <svg {...common}>
          <circle cx="16" cy="16" r="16" fill="#F7931A" />
          <path
            fill="#FFF"
            d="M22.5 14.1c.3-2-1.2-3.1-3.3-3.8l.7-2.7-1.7-.4-.6 2.6c-.4-.1-.9-.2-1.4-.3l.7-2.6-1.7-.4-.7 2.7c-.4-.1-.7-.2-1.1-.3l-2.3-.6-.4 1.8s1.2.3 1.2.3c.7.2.8.6.8 1l-.8 3.2c0 .1.1.1.2.1h-.2l-1.1 4.5c-.1.2-.3.5-.8.4 0 0-1.2-.3-1.2-.3l-.8 1.9 2.2.5c.4.1.8.2 1.2.3l-.7 2.7 1.7.4.7-2.7c.5.1.9.2 1.4.4l-.7 2.7 1.7.4.7-2.7c2.8.5 5 .3 5.9-2.2.7-2.1 0-3.3-1.5-4.1 1.1-.3 1.9-1 2.1-2.5zm-3.8 5.3c-.5 2.1-4 1-5.1.7l.9-3.7c1.1.3 4.8.8 4.2 3zm.5-5.3c-.5 1.9-3.4.9-4.3.7l.8-3.3c1 .2 4 .7 3.5 2.6z"
          />
        </svg>
      );

    case "ETH":
      return (
        <svg {...common}>
          <circle cx="16" cy="16" r="16" fill="#627EEA" />
          <polygon fill="#FFF" fillOpacity="0.65" points="16,5.5 16,13.4 22.7,16.4" />
          <polygon fill="#FFF" points="16,5.5 9.3,16.4 16,13.4" />
          <polygon fill="#FFF" fillOpacity="0.65" points="16,21.2 16,26.5 22.7,17.7" />
          <polygon fill="#FFF" points="16,26.5 16,21.2 9.3,17.7" />
          <polygon fill="#FFF" fillOpacity="0.3" points="16,19.9 22.7,16.4 16,13.4" />
          <polygon fill="#FFF" fillOpacity="0.55" points="9.3,16.4 16,19.9 16,13.4" />
        </svg>
      );

    case "BNB":
      return (
        <svg {...common}>
          <circle cx="16" cy="16" r="16" fill="#F3BA2F" />
          <path
            fill="#FFF"
            d="M12.1 14.4L16 10.5l3.9 3.9 2.3-2.3L16 6l-6.2 6.1 2.3 2.3zm-6.1 1.6l2.3-2.3 2.3 2.3-2.3 2.3L6 16zm6.1 1.6L16 21.5l3.9-3.9 2.3 2.3L16 26l-6.2-6.1 2.3-2.3zm9.3-1.6l2.3-2.3L26 16l-2.3 2.3-2.3-2.3zM18.3 16L16 13.7 13.7 16 16 18.3 18.3 16z"
          />
        </svg>
      );

    case "XRP":
      return (
        <svg {...common}>
          <circle cx="16" cy="16" r="15.2" fill="#181616" stroke="#989390" strokeWidth="1.5" />
          <path
            fill="#FFF"
            d="M22.2 9.5h2.4l-5 5a5.1 5.1 0 0 1-7.2 0l-5-5h2.4l3.8 3.8a3.4 3.4 0 0 0 4.8 0l3.8-3.8zm-12.4 13H7.4l5-5a5.1 5.1 0 0 1 7.2 0l5 5h-2.4l-3.8-3.8a3.4 3.4 0 0 0-4.8 0l-3.8 3.8z"
          />
        </svg>
      );

    case "SOL":
      return (
        <svg {...common}>
          <defs>
            <linearGradient id={solGradId} x1="6" y1="26" x2="26" y2="6" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stopColor="#9945FF" />
              <stop offset="100%" stopColor="#14F195" />
            </linearGradient>
          </defs>
          <circle cx="16" cy="16" r="15.2" fill="#100F0F" stroke={`url(#${solGradId})`} strokeWidth="1.6" />
          <path fill={`url(#${solGradId})`} d="M10.4 10.0h11.6l-1.9 2.3H8.5l1.9-2.3z" />
          <path fill={`url(#${solGradId})`} d="M8.5 14.8h11.6l1.9 2.4H10.4l-1.9-2.4z" />
          <path fill={`url(#${solGradId})`} d="M10.4 19.7h11.6l-1.9 2.3H8.5l1.9-2.3z" />
        </svg>
      );

    case "DOGE":
      return (
        <svg {...common}>
          <circle cx="16" cy="16" r="16" fill="#C2A633" />
          <path
            fill="#FFF"
            d="M11.5 9.2h4.9c4.1 0 6.8 2.6 6.8 6.8s-2.7 6.8-6.8 6.8h-4.9V9.2zm2.8 2.5v8.6h2c2.5 0 4-1.6 4-4.3s-1.5-4.3-4-4.3h-2z"
          />
          <rect x="9.5" y="14.9" width="7.2" height="2.2" rx="1" fill="#FFF" />
        </svg>
      );

    case "TRX":
      return (
        <svg {...common}>
          <circle cx="16" cy="16" r="16" fill="#EF0027" />
          <path
            fill="none"
            stroke="#FFF"
            strokeWidth="1.7"
            strokeLinejoin="round"
            d="M8.5 9.6l15 2.7-9.6 11.4-5.4-14.1zm15 2.7l-6.7 2.4-8.3-5.1m8.3 5.1l-2.9 9"
          />
        </svg>
      );

    case "ADA":
      return (
        <svg {...common}>
          <circle cx="16" cy="16" r="16" fill="#0033AD" />
          <circle cx="16" cy="16" r="2.2" fill="#FFF" />
          <circle cx="16" cy="10.2" r="1.4" fill="#FFF" />
          <circle cx="16" cy="21.8" r="1.4" fill="#FFF" />
          <circle cx="11" cy="13.1" r="1.4" fill="#FFF" />
          <circle cx="21" cy="13.1" r="1.4" fill="#FFF" />
          <circle cx="11" cy="18.9" r="1.4" fill="#FFF" />
          <circle cx="21" cy="18.9" r="1.4" fill="#FFF" />
          <circle cx="16" cy="6.6" r="0.9" fill="#FFF" fillOpacity="0.85" />
          <circle cx="16" cy="25.4" r="0.9" fill="#FFF" fillOpacity="0.85" />
          <circle cx="7.9" cy="11.3" r="0.9" fill="#FFF" fillOpacity="0.85" />
          <circle cx="24.1" cy="11.3" r="0.9" fill="#FFF" fillOpacity="0.85" />
          <circle cx="7.9" cy="20.7" r="0.9" fill="#FFF" fillOpacity="0.85" />
          <circle cx="24.1" cy="20.7" r="0.9" fill="#FFF" fillOpacity="0.85" />
        </svg>
      );

    case "LINK":
      return (
        <svg {...common}>
          <circle cx="16" cy="16" r="16" fill="#2A5ADA" />
          <polygon
            points="16,7.2 23.4,11.5 23.4,20.5 16,24.8 8.6,20.5 8.6,11.5"
            fill="none"
            stroke="#FFF"
            strokeWidth="2.8"
            strokeLinejoin="round"
          />
        </svg>
      );

    case "LTC":
      return (
        <svg {...common}>
          <circle cx="16" cy="16" r="16" fill="#345D9D" />
          <path
            fill="#FFF"
            d="M15.6 9.2h3.1l-1.5 5.4 2.2-.8-.6 2.1-2.2.8-1 3.7h6.3l-.7 2.5H11.4l1.5-5.3-1.8.6.6-2.1 1.8-.6 2.1-6.3z"
          />
        </svg>
      );

    case "AVAX":
      return (
        <svg {...common}>
          <circle cx="16" cy="16" r="16" fill="#E84142" />
          <path
            fill="#FFF"
            d="M16.1 8.4l-7.2 12.6h4.2l3-5.4 3 5.4h4.2L16.1 8.4zm4.8 8.8l-2.1 3.8h4.2l-2.1-3.8z"
          />
        </svg>
      );

    case "NEAR":
      return (
        <svg {...common}>
          <circle cx="16" cy="16" r="15.2" fill="#100F0F" stroke="#00EC97" strokeWidth="1.6" />
          <path
            fill="none"
            stroke="#FFF"
            strokeWidth="2.2"
            strokeLinecap="round"
            strokeLinejoin="round"
            d="M10.5 22V10l11 12V10"
          />
        </svg>
      );

    default:
      return (
        <svg {...common}>
          <circle cx="16" cy="16" r="15.2" fill="#181616" stroke="#524B47" strokeWidth="1.6" />
          <text
            x="16"
            y="20"
            textAnchor="middle"
            fill="#EFEFEF"
            fontSize="10"
            fontWeight="700"
            fontFamily="system-ui, sans-serif"
          >
            {base.slice(0, 3)}
          </text>
        </svg>
      );
  }
};
