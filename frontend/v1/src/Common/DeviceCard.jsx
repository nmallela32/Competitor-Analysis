import React from 'react';
import attLogo from "../Assests/at&t.png";
import tmobileLogo from "../Assests/t-mobile.png";
import verizonLogo from "../Assests/verizon.png";
import smartphoneIcon from '../Assests/smartphone.png';

export default function DeviceCard({ device }) {
  const carrier = device.carrier_name?.toLowerCase() || "";

  const getLogo = () => {
    if (carrier === "verizon") return verizonLogo;
    if (carrier === "att" || carrier === "at&t") return attLogo;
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
            {getLogo() && <img src={getLogo()} alt={`${device.carrier_name} logo`} />}
            <span className="deal-device-badge">
              {device.model} {device.storage}
            </span>
          </div>
        </div>
      </div>

      <div className="deal-card-content">
        <div className="deal-pricing-details">
          <div className="monthly-credit">
            <span className="price-label">Price: </span>
            <span className="price-value">{device.price}</span>
          </div>
        </div>

        <div className="deal-location">
          <span className="deal-term-label">Location: </span>
          <span className="price-value">
            {device.city}, {device.state} {device.zip_code}
          </span>
        </div>

        <div className="deal-availability">
          <span className="deal-term-label">Availability: </span>
          <span className="price-value">{device.availability}</span>
        </div>

        <div className="deal-row">
            <span className="price-label">Date:</span>
            <span className="price-value">{device.date}</span>
          </div>

        <div className='device-card-phone-img'>
          <img
            src={smartphoneIcon}
            alt="Smartphone Icon"
            className="smartphone-icon"
          />
        </div>
      </div>
    </div>
  );
}
