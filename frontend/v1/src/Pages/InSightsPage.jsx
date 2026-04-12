import React, { useEffect, useState, useRef } from "react";
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  Layer,
  Rectangle,
} from "recharts";
import "../css/InSightsPage.css";
import { getPromoActivityCall } from "../api";
import attLogo from "../Assests/at&t.png";
import tmobileLogo from "../Assests/t-mobile.png";
import verizonLogo from "../Assests/verizon.png";

export default function InSightsPage() {
  const today = new Date();
  const oneWeekAgo = new Date();
  oneWeekAgo.setDate(today.getDate() - 7);
  const formatDate = (d) => d.toISOString().split("T")[0];
  const [promoData, setPromoData] = useState([]);
  const [groupBy, setGroupBy] = useState("day");
  const [fromdate, setFromDate] = useState(formatDate(oneWeekAgo));
  const [todate, setToDate] = useState(formatDate(today));
  const [isLoading, setIsLoading] = useState(false);
  const [carrierKeys, setCarrierKeys] = useState([]);
  const [selectedPeriod, setSelectedPeriod] = useState(null);
  const [brandData, setBrandData] = useState([]);
  const [brandFilter, setBrandFilter] = useState("All");
  const [modelFilter, setModelFilter] = useState("");
  const [cityFilter, setCityFilter] = useState("All");
  const [cityList, setCityList] = useState(["All"]);
  const drilldownRef = useRef(null);

  const normalizeKey = (key) => {
    if (!key) return key;
    const lower = key.toLowerCase();
    if (lower.includes("att") || lower.includes("at&t")) return "AT&T";
    if (lower.includes("t-mobile") || lower.includes("tmobile")) return "T-Mobile";
    if (lower.includes("verizon")) return "Verizon";
    return key.charAt(0).toUpperCase() + key.slice(1);
  };

  const processData = (rawData) => {
    const normalizedData = rawData.map((entry) => {
      const newObj = { period: entry.period };
      Object.keys(entry).forEach((k) => {
        if (k !== "period") {
          const newKey = normalizeKey(k);
          newObj[newKey] = entry[k];
        }
      });
      return newObj;
    });
    const keys = Array.from(
      new Set(normalizedData.flatMap((d) => Object.keys(d).filter((k) => k !== "period")))
    );
    setCarrierKeys(keys);
    return normalizedData;
  };

  const fetchPromoCall = async () => {
    setIsLoading(true);
    setSelectedPeriod(null);
    setBrandData([]);
    try {
      const payload = { fromdate, todate, brandFilter, modelFilter, cityFilter };
      const data = await getPromoActivityCall(payload);
      if (data?.status === "success") {
        const processed = processData(data?.data?.data || []);
        setPromoData(processed);
        setGroupBy(data?.data?.group_by || "day");
      }
    } catch (err) {
      console.error("Failed to fetch promo activity", err);
    } finally {
      setIsLoading(false);
    }
  };

  const fetchCityList = async () => {
    try {
      const payload = {listType: "city"}
      const data = await getPromoActivityCall(payload);
      if (data?.data?.group_by === "city_list" && Array.isArray(data?.data?.data)) {
        setCityList(data.data.data);
      }
    } catch (err) {
      console.error("Failed to fetch city list", err);
    }
  };

  const fetchBrandData = async (period) => {
    setIsLoading(true);
    try {
      const payload = { period, cityFilter, brandFilter, modelFilter };
      const data = await getPromoActivityCall(payload);
      if (data?.status === "success") {
        const list = data?.data?.data || [];
        const normalized = list.map((entry) => {
          const newObj = { brand: entry.brand };
          Object.keys(entry).forEach((k) => {
            if (k !== "brand") {
              const newKey = normalizeKey(k);
              newObj[newKey] = entry[k];
            }
          });
          return newObj;
        });
        setBrandData(normalized);
      }
    } catch (err) {
      console.error("Failed to fetch brand data", err);
    } finally {
      setIsLoading(false);
    }
  };

  const getMonthAndWeekInMonth = (year, week) => {
    const simple = new Date(year, 0, 1 + (week - 1) * 7);
    const dayOfWeek = simple.getDay();
    const monday = new Date(simple);
    monday.setDate(simple.getDate() - ((dayOfWeek + 6) % 7));
    const monthNames = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    const monthName = monthNames[monday.getMonth()];
    const firstDayOfMonth = new Date(monday.getFullYear(), monday.getMonth(), 1);
    const diffDays = Math.floor((monday - firstDayOfMonth) / (1000 * 60 * 60 * 24));
    const weekOfMonth = Math.floor(diffDays / 7) + 1;
    return `${monthName}(Week ${weekOfMonth})`;
  };

  const formatXAxis = (value) => {
    if (!value) return "";
    if (groupBy === "week") {
      const [year, weekStr] = value.split("-W");
      return getMonthAndWeekInMonth(year, parseInt(weekStr));
    }
    if (groupBy === "month") {
      const [year, month] = value.split("-");
      const monthNames = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
      return `${monthNames[parseInt(month) - 1]} ${year}`;
    }
    if (groupBy === "day") {
      const date = new Date(value);
      return date.toLocaleDateString("en-GB", { day: "2-digit", month: "short" });
    }
    return value;
  };

  useEffect(() => {
    fetchPromoCall();
    fetchCityList();
  }, []);

  const carrierColors = {
    "AT&T": "#93c5fd",
    "T-Mobile": "#f9a8d4",
    "Verizon": "#fca5a5",
  };

  const carrierLogos = {
    "AT&T": attLogo,
    "T-Mobile": tmobileLogo,
    "Verizon": verizonLogo,
  };

  const CustomBar = (props) => {
    const { x, y, width, height, fill, dataKey } = props;
    const logo = carrierLogos[dataKey];
    if (height <= 0) return null;
    const adjustedHeight = Math.max(height, 8);
    const barY = y + (height < 8 ? height - adjustedHeight : 0);
    const barCenterX = x + width / 2;
    const logoSize = 24;
    const isSmall = height < 30;
    const logoY = isSmall ? barY - logoSize - 4 : y + height / 2 - logoSize / 2;
    return (
      <Layer>
        <Rectangle
          x={x}
          y={barY}
          width={width}
          height={adjustedHeight}
          fill={fill}
          radius={[6, 6, 0, 0]}
        />
        {logo && (
          <image
            href={logo}
            x={barCenterX - logoSize / 2}
            y={logoY}
            height={logoSize}
            width={logoSize}
            opacity={0.9}
          />
        )}
      </Layer>
    );
  };

  const handleBarClick = (period) => {
    setSelectedPeriod(period);
    fetchBrandData(period);
  };

  useEffect(() => {
    if (selectedPeriod && drilldownRef.current) {
      drilldownRef.current.scrollIntoView({ behavior: "smooth", block: "start" });
      drilldownRef.current.classList.add("highlight");
      setTimeout(() => drilldownRef.current?.classList.remove("highlight"), 1000);
    }
  }, [selectedPeriod]);

  return (
    <div className="insights-page">
      <h1 className="page-title">Promo Activity</h1>
      <div className="insights-filters">
        <div>
          <label>From Date: </label>
          <input type="date" value={fromdate} onChange={(e) => setFromDate(e.target.value)} />
        </div>
        <div>
          <label>To Date: </label>
          <input type="date" value={todate} onChange={(e) => setToDate(e.target.value)} />
        </div>
        <div>
          <label>City: </label>
          <select value={cityFilter} onChange={(e) => setCityFilter(e.target.value)}>
            {cityList.map((city) => (
              <option key={city} value={city}>
                {city}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label>Brand: </label>
          <select value={brandFilter} onChange={(e) => setBrandFilter(e.target.value)}>
            {["All", "Apple", "Samsung", "Motorola", "Google", "Others"].map((b) => (
              <option key={b} value={b}>
                {b}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label>Model: </label>
          <input
            type="text"
            placeholder="Enter model name..."
            value={modelFilter}
            onChange={(e) => setModelFilter(e.target.value)}
          />
        </div>
        <button
          onClick={fetchPromoCall}
          disabled={!fromdate || !todate || isLoading}
          className={`insights-apply-btn ${!fromdate || !todate ? "disabled" : ""}`}
        >
          {isLoading ? "Loading..." : "Apply"}
        </button>
      </div>
      {promoData.length > 0 && (
        <div className="chart-card">
          <h3 className="chart-title">Promo Code Count ({groupBy})</h3>
          <div className="chart-container">
            <ResponsiveContainer width="100%" height={350}>
              <BarChart
                data={promoData}
                margin={{ top: 20, right: 30, left: 20, bottom: 5 }}
                onClick={(data) => {
                  if (data?.activeLabel) handleBarClick(data.activeLabel);
                }}
              >
                <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
                <XAxis dataKey="period" tickFormatter={formatXAxis} />
                <YAxis label={{ value: "Promo Count", angle: -90, position: "insideLeft" }} />
                <Tooltip labelFormatter={formatXAxis} />
                {carrierKeys.map((key) => (
                  <Bar
                    key={key}
                    dataKey={key}
                    shape={<CustomBar dataKey={key} />}
                    fill={carrierColors[key] || "#d1d5db"}
                    barSize={40}
                  />
                ))}
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}
      {selectedPeriod && brandData.length > 0 && (
        <div className="chart-card fade-in" ref={drilldownRef}>
          <div className="chart-header">
            <h3 className="chart-title">
              Brand Wise Offers
              <span className="chart-period">
                {selectedPeriod ? `(${formatXAxis(selectedPeriod)})` : ""}
              </span>
            </h3>
            <button className="close-btn" onClick={() => setSelectedPeriod(null)}>✕</button>
          </div>
          <ResponsiveContainer width="100%" height={350}>
            <BarChart data={brandData} margin={{ top: 20, right: 30, left: 20, bottom: 5 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
              <XAxis dataKey="brand" />
              <YAxis label={{ value: "Offer Count", angle: -90, position: "insideLeft" }} />
              <Tooltip />
              {carrierKeys.map((key) => (
                <Bar
                  key={key}
                  dataKey={key}
                  shape={<CustomBar dataKey={key} />}
                  fill={carrierColors[key] || "#d1d5db"}
                  barSize={40}
                />
              ))}
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
      {isLoading && (
        <div className="loader-overlay">
          <div className="loader"></div>
          <p>{isLoading ? "Fetching insights..." : "Fetching brand data..."}</p>
        </div>
      )}
    </div>
  );
}