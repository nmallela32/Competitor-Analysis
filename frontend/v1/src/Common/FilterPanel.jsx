// src/components/Common/FilterPanel.jsx
import React, { useState } from "react";
import "../css/FilterPanel.css";

function FilterPanel({ filters, onApply, onClear }) {
  const [localFilters, setLocalFilters] = useState(filters);

  const handleChange = (e) => {
    const { name, value } = e.target;
    setLocalFilters((prev) => ({ ...prev, [name]: value }));
  };

  const handleApply = () => {
    onApply(localFilters);
  };

  const handleClear = () => {
    setLocalFilters({
      fromDate: "",
      toDate: "",
      carrier: "",
      location: "",
      priceMin: null,
      priceMax: null,
    });
    onClear();
  };

  return (
    <div className="filter-panel">
      {/* ✅ Added this heading line */}
      <h3 className="section-heading">Filters</h3>

      <div className="filter-grid">
        <div className="filter-item">
          <label>Carrier</label>
          <select
            name="carrier"
            value={localFilters.carrier}
            onChange={handleChange}
          >
            <option>All</option>
            <option>Verizon</option>
            <option>AT&T</option>
            <option>T-Mobile</option>
          </select>
        </div>

        <div className="filter-item">
          <label>From Date</label>
          <input
            type="date"
            name="fromDate"
            value={localFilters.fromDate}
            onChange={handleChange}
          />
        </div>

        <div className="filter-item">
          <label>To Date</label>
          <input
            type="date"
            name="toDate"
            value={localFilters.toDate}
            onChange={handleChange}
          />
        </div>

        <div className="filter-item">
          <label>Location</label>
          <input
            type="text"
            name="location"
            placeholder="Enter city or area"
            value={localFilters.location}
            onChange={handleChange}
          />
        </div>

        <div className="filter-item">
          <label>Price Min</label>
          <input
            type="number"
            name="priceMin"
            placeholder="Min"
            value={localFilters.priceMin || ""}
            onChange={handleChange}
          />
        </div>

        <div className="filter-item">
          <label>Price Max</label>
          <input
            type="number"
            name="priceMax"
            placeholder="Max"
            value={localFilters.priceMax || ""}
            onChange={handleChange}
          />
        </div>
      </div>

      <div className="filter-actions">
        <button className="apply-btn" onClick={handleApply}>
          Apply
        </button>
        <button className="clear-btn" onClick={handleClear}>
          Clear
        </button>
      </div>
    </div>
  );
}

export default FilterPanel;
