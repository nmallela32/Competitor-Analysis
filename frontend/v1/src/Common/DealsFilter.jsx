import React from "react";

export default function DealsFilter({
  activeTab,
  filters,
  handleChange,
  handleApply,
  handleClear,
}) {
  const isApplyEnabled = Boolean(filters.fromDate) && Boolean(filters.toDate);
  const isClearEnabled = Object.values(filters).some((v) => v && v !== "All");

  return (
    <section className="deals-filters-panel">
      <div className="panel-title">Filters</div>
      <div className="filter-controls">
        <div className="filter-group">
          <label>From Date:</label>
          <input
            type="date"
            value={filters.fromDate}
            onChange={(e) => handleChange("fromDate", e.target.value)}
          />
        </div>
        <div className="filter-group">
          <label>To Date:</label>
          <input
            type="date"
            value={filters.toDate}
            onChange={(e) => handleChange("toDate", e.target.value)}
          />
        </div>
        <div className="filter-group">
          <label>Location:</label>
          <input
            type="text"
            placeholder="Enter location"
            value={filters.location}
            onChange={(e) => handleChange("location", e.target.value)}
          />
        </div>
        <div className="filter-group">
          <label>Carrier:</label>
          <select
            value={filters.carrier}
            onChange={(e) => handleChange("carrier", e.target.value)}
          >
            <option value="All">All</option>
            <option value="Verizon">Verizon</option>
            <option value="AT&T">AT&T</option>
            <option value="T-Mobile">T-Mobile</option>
          </select>
        </div>
        <div className="filter-group">
          <label>Brand:</label>
          <select
            value={filters.brand}
            onChange={(e) => handleChange("brand", e.target.value)}
          >
            <option value="All">All</option>
            <option value="Apple">Apple</option>
            <option value="Samsung">Samsung</option>
            <option value="Google">Google</option>
            <option value="Motorola">Motorola</option>
            <option value="Others">Others</option>
          </select>
        </div>

        <div className="filter-group">
          <label>Model:</label>
          <input
            type="text"
            placeholder="Enter model name"
            value={filters.model}
            onChange={(e) => handleChange("model", e.target.value)}
          />
        </div>
        {activeTab === "devices" && (
          <>
            <div className="filter-group">
              <label>Price ($/mo):</label>
              <div
                style={{ display: "flex", gap: "8px", alignItems: "center" }}
              >
                <input
                  type="number"
                  min="0"
                  placeholder="Min"
                  value={filters.priceMin || ""}
                  onChange={(e) => {
                    const v = e.target.value;
                    if (v === "" || parseFloat(v) >= 0)
                      handleChange("priceMin", v);
                  }}
                  onKeyDown={(e) => {
                    if (["e", "E", "+", "-", "."].includes(e.key))
                      e.preventDefault();
                  }}
                  style={{ width: "80px", padding: "6px" }}
                />
                <span>to</span>
                <input
                  type="number"
                  min="0"
                  placeholder="Max"
                  value={filters.priceMax || ""}
                  onChange={(e) => {
                    const v = e.target.value;
                    if (v === "" || parseFloat(v) >= 0)
                      handleChange("priceMax", v);
                  }}
                  onKeyDown={(e) => {
                    if (["e", "E", "+", "-", "."].includes(e.key))
                      e.preventDefault();
                  }}
                  style={{ width: "80px", padding: "6px" }}
                />
              </div>
            </div>
          </>
        )}
      </div>
      <div className="deals-filter-actions">
        <button onClick={handleApply} disabled={!isApplyEnabled}>
          Apply
        </button>
        <button onClick={handleClear} disabled={!isClearEnabled}>
          Clear
        </button>
      </div>
    </section>
  );
}
