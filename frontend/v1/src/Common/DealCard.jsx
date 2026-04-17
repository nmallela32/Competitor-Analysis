import React from 'react';
import '../css/DealCard.css';
import attLogo from "../Assests/at&t.png";
import tmobileLogo from "../Assests/t-mobile.png";
import verizonLogo from "../Assests/verizon.png";

export default function DealCard({ deal }) {
  const carrier = deal?.carrier?.toLowerCase() || "";

  const getLogo = () => {
    if (carrier === "verizon") return verizonLogo;
    if (carrier === "at&t" || carrier === "att") return attLogo;
    if (carrier === "t-mobile" || carrier === "tmobile") return tmobileLogo;
    return null;
  };

  const getBorderColor = () => {
    if (carrier === "verizon") return "2px solid #D52B1E";
    if (carrier === "at&t" || carrier === "att") return "2px solid #00a8e0";
    if (carrier === "t-mobile" || carrier === "tmobile") return "2px solid #ED008C";
    return "1px solid #ccc";
  };

  return (
    <div className="deal-card" style={{ border: getBorderColor() }}>
      <div className="deal-card-header">
        <div className="deal-header-content">
          <div className="deal-brand-info">
            <span className="deal-carrier-name">
              {getLogo() && <img src={getLogo()} alt={`${deal.carrier} logo`} />}
            </span>
          </div>
          <div className="deal-headline">{deal.deal_name}</div>
        </div>
      </div>

      <div className="deal-card-content">
        <div className="deal-pricing-details">
          <div className="deal-row">
            <span className="price-label">Date:</span>
            <span className="price-value">{deal.date}</span>
          </div>
        </div>

        <div className="deal-term">
          <div className="deal-row">
            <span className="price-label">Available In:</span>
            <span className="price-value">
              {deal.city}, {deal.state}, {deal.zip_code}
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}
