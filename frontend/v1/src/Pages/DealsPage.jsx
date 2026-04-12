import React, { useEffect, useState } from "react";
import DealCard from "../Common/DealCard";
import DeviceCard from "../Common/DeviceCard";
import DealsFilter from "../Common/DealsFilter";
import "../css/DealsPage.css";
import { getDealsCall, getDevicesCall } from "../api";

export default function DealsPage() {
  const today = new Date();
  const yesterday = new Date();
  yesterday.setDate(today.getDate() - 1);

  const formatDate = (d) => d.toISOString().split("T")[0];

  const defaultFilters = {
    brand: "All",
    model: "",
    storage_gb: "All",
    carrier: "All",
    fromDate: formatDate(yesterday),
    toDate: formatDate(today),
    location: "",
    priceMin: "",
    priceMax: "",
  };

  const emptyFilters = {
    brand: "All",
    model: "",
    storage_gb: "All",
    carrier: "All",
    fromDate: "",
    toDate: "",
    location: "",
    priceMin: "",
    priceMax: "",
  };

  const [filters, setFilters] = useState(defaultFilters);
  const [results, setResults] = useState([]);
  const [activeTab, setActiveTab] = useState("deals");
  const [selectedItem, setSelectedItem] = useState(null);
  const [isLoading, setIsLoading] = useState(false);

  const fetchDeals = async (payload) => {
    setIsLoading(true);
    try {
      const dealPayload = {
        brand: payload.brand,
        model: payload.model,
        carrier: payload.carrier,
        fromDate: payload.fromDate,
        toDate: payload.toDate,
        location: payload.location,
      };
      const data = await getDealsCall(dealPayload);
      setResults(data?.deals || []);
    } finally {
      setIsLoading(false);
    }
  };

  const fetchDevices = async (payload) => {
    setIsLoading(true);
    try {
      const devicePayload = {
        brand: payload.brand,
        model: payload.model,
        storage_gb: payload.storage_gb,
        carrier:
          payload?.carrier?.toLowerCase()?.includes("at") ? "att" : payload?.carrier,
        fromDate: payload.fromDate,
        toDate: payload.toDate,
        location: payload.location,
        priceMin: payload.priceMin ? Number(payload.priceMin) : undefined,
        priceMax: payload.priceMax ? Number(payload.priceMax) : undefined,
      };
      const data = await getDevicesCall(devicePayload);
      setResults(data?.devices || []);
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    if (activeTab === "deals") fetchDeals(filters);
    else fetchDevices(filters);
  }, [activeTab]);

  const handleApply = () => {
    if (activeTab === "deals") fetchDeals(filters);
    else fetchDevices(filters);
  };

  const handleClear = () => {
    setFilters(emptyFilters);
    setResults([]);
  };

  const handleChange = (field, value) =>
    setFilters((prev) => ({ ...prev, [field]: value }));

  return (
    <div className={`deals-page ${selectedItem ? "with-details" : ""}`}>
      <DealsFilter
        activeTab={activeTab}
        filters={filters}
        handleChange={handleChange}
        handleApply={handleApply}
        handleClear={handleClear}
      />

      <section className="deals-grid-section">
        <div className="deals-tabs">
          <button
            className={activeTab === "deals" ? "active" : "inactive"}
            onClick={() => {
              setActiveTab("deals");
              setFilters(defaultFilters);
              setSelectedItem(null);
            }}
          >
            Deals
          </button>
          <button
            className={activeTab === "devices" ? "active" : "inactive"}
            onClick={() => {
              setActiveTab("devices");
              setFilters(defaultFilters);
              setSelectedItem(null);
            }}
          >
            Devices
          </button>
        </div>

        <div className="deals-container">
          {activeTab === "deals" &&
            (results?.length === 0 ? (
              <div className="no-results">No deals match the filters.</div>
            ) : (
              results.map((deal) => (
                <div
                  key={deal.id}
                  onClick={() => setSelectedItem({ type: "deal", data: deal })}
                >
                  <DealCard deal={deal} />
                </div>
              ))
            ))}

          {activeTab === "devices" &&
            (results?.length === 0 ? (
              <div className="no-results">No devices found.</div>
            ) : (
              results.map((device, index) => (
                <div
                  key={index}
                  onClick={() =>
                    setSelectedItem({ type: "device", data: device })
                  }
                >
                  <DeviceCard device={device} />
                </div>
              ))
            ))}
        </div>
      </section>

      {selectedItem && (
        <section className="details-panel">
          <button className="close-btn" onClick={() => setSelectedItem(null)}>
            ✖
          </button>

          <div>
            <h3>
              {selectedItem.type === "deal"
                ? "Deal Details"
                : "Device Details"}
            </h3>

            {Object.entries(selectedItem.data).map(([key, value]) => (
              <p key={key}>
                <strong>{key}:</strong> {String(value || "-")}
              </p>
            ))}
          </div>
        </section>
      )}
      {isLoading && (
        <div className="loader-overlay">
          <div className="loader"></div>
          <p>{activeTab === "deals" ? "Fetching Deals..." : "Fetching Devices..."}</p>
        </div>
      )}
    </div>
  );
}
