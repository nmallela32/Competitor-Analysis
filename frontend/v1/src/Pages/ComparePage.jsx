// src/components/Compare/ComparePage.jsx
import React, { useEffect, useRef, useState } from "react";
import FilterPanel from "../Common/FilterPanel";
import { getComparePlans } from "../api";
import "../css/ComparePage.css";
import ComparisonCard from "../Common/ComparisonCard";

const ymd = (d) => {
  const off = d.getTimezoneOffset();
  const d2 = new Date(d.getTime() - off * 60000);
  return d2.toISOString().slice(0, 10);
};

const today = new Date();
const yesterday = new Date(today.getTime() - 24 * 60 * 60 * 1000);

const DEFAULT_FILTERS = {
  fromDate: ymd(yesterday),
  toDate: ymd(today),
  carrier: "All",
  location: "",
  priceMin: null,
  priceMax: null,
};

function ComparePage() {
  const [plans, setPlans] = useState([]);
  const [filterValues, setFilterValues] = useState(DEFAULT_FILTERS);
  const scrollBoxRef = useRef(null);
  const [showLeftArrow, setShowLeftArrow] = useState(false);
  const [showRightArrow, setShowRightArrow] = useState(false);
  const [loading, setLoading] = useState(false);

  const loadPlans = async (filters) => {
    setLoading(true);
    try {
      const payload = {
        ...filters,
        priceMin: filters.priceMin ? Number(filters.priceMin) : null,
        priceMax: filters.priceMax ? Number(filters.priceMax) : null,
      };

      const response = await getComparePlans(payload);
      const plansResult = response?.comparisonResults;

      if (plansResult && Array.isArray(plansResult)) {
        setPlans(plansResult);
      } else {
        setPlans([]);
      }
    } finally {
      setLoading(false);
    }
  };

  const applyFilters = (newFilters) => {
    setFilterValues(newFilters);
    loadPlans(newFilters);
  };

  const clearFilters = () => {
    const emptyFilters = {
      fromDate: "",
      toDate: "",
      carrier: "",
      location: "",
      priceMin: null,
      priceMax: null,
    };
    setFilterValues(emptyFilters);
    setPlans([]);
  };

  useEffect(() => {
    loadPlans(DEFAULT_FILTERS);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const updateArrowButtons = () => {
    const box = scrollBoxRef.current;
    if (!box) return;

    const scrolledLeft = box.scrollLeft;
    const visibleWidth = box.clientWidth;
    const totalScrollWidth = box.scrollWidth;

    setShowLeftArrow(scrolledLeft > 0);
    setShowRightArrow(scrolledLeft + visibleWidth < totalScrollWidth - 1);
  };

  const scrollCards = (direction) => {
    const box = scrollBoxRef.current;
    if (!box) return;

    const oneCard = box.querySelector(".comparison-card");
    const cardWidth = oneCard?.offsetWidth || 260;
    const gap = parseInt(
      getComputedStyle(box).getPropertyValue("--card-gap") || "16",
      10
    );
    const scrollAmount = direction * (cardWidth + gap);
    box.scrollBy({ left: scrollAmount, behavior: "smooth" });
  };

  useEffect(() => {
    updateArrowButtons();

    const box = scrollBoxRef.current;
    if (!box) return;

    const onScroll = () => updateArrowButtons();
    const onResize = () => updateArrowButtons();

    box.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onResize);

    return () => {
      box.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onResize);
    };
  }, [plans.length]);

  const hasPlans = plans.length > 0;

  return (
    <div className="compare-page">
      <FilterPanel
        filters={filterValues}
        onApply={applyFilters}
        onClear={clearFilters}
      />

      <div className="results-section">
        {!hasPlans && (
          <div className="no-results-text">
            No results yet.
            <span className="note">Apply filters to load available plans.</span>
          </div>
        )}

        {hasPlans && (
          <div className="scrollable-section">
            <h3 className="section-heading">Plans</h3>

            <div className="scroll-box-container">
              {showLeftArrow && (
                <button
                  className="scroll-arrow left"
                  onClick={() => scrollCards(-1)}
                  aria-label="Scroll left"
                >
                  <span className="arrow-icon"></span>
                </button>
              )}

              <div className="scroll-box" ref={scrollBoxRef}>
                {plans.map((plan, index) => (
                  <div className="card-wrapper" key={index}>
                    <ComparisonCard plan={plan} />
                  </div>
                ))}
              </div>

              {showRightArrow && (
                <button
                  className="scroll-arrow right"
                  onClick={() => scrollCards(1)}
                  aria-label="Scroll right"
                >
                  <span className="arrow-icon"></span>
                </button>
              )}
            </div>
          </div>
        )}
      </div>
      {loading && (
        <div className="loader-overlay">
          <div className="loader"></div>
          <p>{"Fetching Plans..."}</p>
        </div>
      )}
    </div>
  );
}

export default ComparePage;
