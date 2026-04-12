import React, { useEffect, useState } from "react";
import iphone from "../Assests/iphone-17.png";
import galaxy from "../Assests/galaxy-s25.png";
import pixel from "../Assests/pixel-10pro.png";
import { getTopDealsCall } from "../api";
import verizonLogo from "../Assests/verizon.png";
import attLogo from "../Assests/at&t.png";
import tmobileLogo from "../Assests/t-mobile.png";

const carrierList = [
  {
    name: "Verizon",
    bg: "#D52B1E",
    img: iphone,
    logo: verizonLogo,
  },
  {
    name: "AT&T",
    bg: "#00a8e0",
    img: galaxy,
    logo: attLogo,
  },
  {
    name: "T-Mobile",
    bg: "#ED008C",
    img: pixel,
    logo: tmobileLogo,
  },
];

export default function TopDeals() {
  const [hotDeals, setHotDeals] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const today = new Date().toISOString().split("T")[0];

    const fetchDeals = async () => {
      setLoading(true);
      try {
        const results = await Promise.allSettled(
          carrierList.map(async (carrier) => {
            const payload = { carrier: carrier.name, today };

            try {
              const res = await getTopDealsCall(payload);
              const deal = res?.deals?.[0];
              if (deal && deal?.name) {
                return {
                  ...carrier,
                  title: deal?.name,
                  carrier: deal?.carrier,
                  deal_id: deal?.deal_id,
                  date: deal?.date,
                };
              }
              return null;
            } catch (error) {
              console.error(`Error fetching for ${carrier.name}:`, error);
              return null;
            }
          })
        );

        const formatted = results
          .filter((r) => r.status === "fulfilled" && r.value)
          .map((r) => r.value);

        setHotDeals(formatted);
      } catch (err) {
        console.error("Error fetching hot deals:", err);
      } finally {
        setLoading(false);
      }
    };

    fetchDeals();
  }, []);

  if (loading) {
    return (
      <div className="device-tiles">
        <div className="no-deals-message">Loading Hot Deals...</div>
        <div className="loader-overlay">
          <div className="loader"></div>
          <p>{"Fetching Top Deals..."}</p>
        </div>
      </div>
    );
  }

  if (!hotDeals?.length) {
    return (
      <div className="device-tiles">
        <div className="no-deals-message">No Top Deals Available</div>
      </div>
    );
  }

  return (
    <div className="device-tiles">
      {hotDeals?.map((d, i) => (
        <div
          key={i}
          className="device-tile promo-tile"
          style={{ borderColor: d.bg }}
        >
          <div className="device-info">
            <img src={d.logo} alt={d?.carrier} />
            <h2>{d?.title}</h2>
            <h3>{d?.date}</h3>
          </div>
          <img
            className="promo-tile-img"
            src={d?.img}
            alt={d?.title || d?.carrier}
          />
        </div>
      ))}
    </div>
  );
}
