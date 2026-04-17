import React, { useState } from 'react';
import '../css/ComparisonCard.css';
import "../css/PlanCard.css";
import verizonLogo from '../Assests/verizon-logo.png';
import attLogo from '../Assests/at&t-logo.png';
import tmobileLogo from '../Assests/tmobile-logo.png';
import downArrow from '../Assests/down-arrow.png';
import { formatDate } from './FormatDates';

function ComparisonCard({ plan }) {
  const {
    carrier_name,
    price,
    name,
    zip_code,
    city,
    state,
    area_name,
    date,
    plan_type,
    multi_line_prices,
    area_code,
  } = plan;

  const [expanded, setExpanded] = useState(false);

  const getLogo = () => {
    if (carrier_name === 'Verizon') return verizonLogo;
    if (carrier_name === 'AT&T') return attLogo;
    if (carrier_name === 'T-Mobile') return tmobileLogo;
    return null;
  };

  // ✅ Convert carrier name to lowercase class for styling
  const carrierClass =
    carrier_name?.toLowerCase().replace('&', '').replace('-', '') || 'verizon';

  return (
    <article className={`plan-card ${carrierClass} ${expanded ? 'expanded' : ''}`}>
      <div className="plan-top">
        {getLogo() && (
          <img
            className="plan-logo"
            src={getLogo()}
            alt={`${carrier_name} logo`}
          />
        )}
      </div>

      <div className="plan-details">
        <h2 className="plan-title">{name}</h2>

        <div className="plan-price">
          <span className="plan-price-amount">${Number(price).toFixed(2)}</span>
          <span className="plan-price-period">/mo</span>
        </div>

        {/* Top meta section */}
        <div className="accordion-content">
          <p>
            <b>Zipcode:</b> {zip_code}
          </p>
          <p>
            <b>Area:</b> {area_name || `${city}, ${state}`}
          </p>
        </div>
      </div>

      <div
        className="plan-arrow-container"
        onClick={() => setExpanded(!expanded)}
      >
        <img
          src={downArrow}
          alt="toggle"
          className={`toggle-arrow ${expanded ? 'rotated' : ''}`}
        />
      </div>

      {expanded && (
        <div className="accordion-content">
          <p>
            <b>Date:</b> {formatDate(date)}
          </p>
          <p>
            <b>Plan type:</b> {plan_type || '—'}
          </p>
          {multi_line_prices && (
            <p>
              <b>Multi-line:</b> {multi_line_prices}
            </p>
          )}
          <p>
            <b>Area code:</b> {area_code}
          </p>
        </div>
      )}
    </article>
  );
}

export default ComparisonCard;
