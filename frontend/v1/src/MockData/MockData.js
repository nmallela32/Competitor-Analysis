export const mockHomePage = {
  quickCards: [
    { carrier: 'Verizon', headlinePrice: 70, oldPrice: 80, hotspotGb: 30, effectivePrice: 65, badge: 'Best Value' },
    { carrier: 'AT&T', headlinePrice: 55, oldPrice: 65, hotspotGb: 0, effectivePrice: 60, badge: 'Best Value' },
    { carrier: 'T-Mobile', headlinePrice: 55, oldPrice: 60, hotspotGb: 0, effectivePrice: 60, badge: 'Best Value' }
  ],
};

export const mockTopPicks = [
  {
    id: 1,
    carrier: 'Verizon',
    planName: 'Unlimited Plus',
    basePrice: 80,
    autopayDiscount: 10,
    effectiveMonthly: 70,
    total36mo: 2520,
    hotspotGb: 30,
    deprioritization: 'After 50GB',
    videoQuality: '4K UHD',
    taxesFeesIncluded: false,
    perks: ['Apple Music', 'Disney+'],
    asOf: 'Aug 25, 2025',
    sourceLink: '#',
    linesMin: 1,
    linesMax: 10
  },
  {
    id: 2,
    carrier: 'AT&T',
    planName: 'Unlimited Premium',
    basePrice: 85,
    autopayDiscount: 10,
    effectiveMonthly: 75,
    total36mo: 2700,
    hotspotGb: 50,
    deprioritization: 'None',
    videoQuality: '4K UHD',
    taxesFeesIncluded: false,
    perks: ['Max', 'AT&T Cloud'],
    asOf: 'Aug 25, 2025',
    sourceLink: '#',
    linesMin: 1,
    linesMax: 10
  },
  {
    id: 3,
    carrier: 'T-Mobile',
    planName: 'Go5G Plus',
    basePrice: 95,
    autopayDiscount: 5,
    effectiveMonthly: 90,
    total36mo: 3240,
    hotspotGb: 50,
    deprioritization: 'None',
    videoQuality: '4K UHD',
    taxesFeesIncluded: true,
    perks: ['Netflix', 'Apple TV+'],
    asOf: 'Aug 25, 2025',
    sourceLink: '#',
    linesMin: 1,
    linesMax: 10
  },
];

export const mockPlans = [
  {
    id: "vz-unlimited-welcome",
    carrier: "Verizon",
    planName: "Unlimited Welcome",
    basePrice: 55.25,
    autopayDiscount: 10,
    effectiveMonthly: 45.25,
    total36mo: 1629,
    hotspotGb: 0,
    deprioritizationNote: "Always deprioritized",
    videoQuality: "480p",
    roamingIntl: false,
    availabilityZip: "75001",
    asOf: "2025-09-12T12:10:06.189Z",
    sourceUrl: "https://verizon.com/plans",
    perks: [],
    lines: 1
  },
  {
    id: "att-unlimited-starter",
    carrier: "AT&T",
    planName: "Unlimited Starter",
    basePrice: 55.25,
    autopayDiscount: 10,
    effectiveMonthly: 45.25,
    total36mo: 1629,
    hotspotGb: 0,
    deprioritizationNote: "Always deprioritized",
    videoQuality: "480p",
    roamingIntl: false,
    availabilityZip: "75001",
    asOf: "2025-09-12T12:10:06.189Z",
    sourceUrl: "https://att.com/plans",
    perks: [],
    lines: 1
  },
  {
    id: "tmo-essentials",
    carrier: "T-Mobile",
    planName: "Essentials",
    basePrice: 51,
    autopayDiscount: 5,
    effectiveMonthly: 46,
    total36mo: 1656,
    hotspotGb: 0,
    deprioritizationNote: "Always deprioritized",
    videoQuality: "480p",
    roamingIntl: false,
    availabilityZip: "75001",
    asOf: "2025-09-12T12:10:06.189Z",
    sourceUrl: "https://t-mobile.com/plans",
    perks: [],
    lines: 1
  },
  {
    id: "att-unlimited-extra",
    carrier: "AT&T",
    planName: "Unlimited Extra",
    basePrice: 63.75,
    autopayDiscount: 10,
    effectiveMonthly: 53.75,
    total36mo: 1935,
    hotspotGb: 15,
    deprioritizationNote: "After 50GB",
    videoQuality: "720p",
    roamingIntl: false,
    availabilityZip: "75001",
    asOf: "2025-09-12T12:10:06.189Z",
    sourceUrl: "https://att.com/plans",
    perks: ["HBO Max"],
    lines: 1
  },
  {
    id: "tmo-magenta",
    carrier: "T-Mobile",
    planName: "Magenta",
    basePrice: 59.5,
    autopayDiscount: 5,
    effectiveMonthly: 54.5,
    total36mo: 1962,
    hotspotGb: 5,
    deprioritizationNote: "After 50GB",
    videoQuality: "720p",
    roamingIntl: true,
    availabilityZip: "75001",
    asOf: "2025-09-12T12:10:06.189Z",
    sourceUrl: "https://t-mobile.com/plans",
    perks: ["Netflix"],
    lines: 1
  },
  {
    id: "vz-unlimited-plus",
    carrier: "Verizon",
    planName: "Unlimited Plus",
    basePrice: 68,
    autopayDiscount: 10,
    effectiveMonthly: 58,
    total36mo: 2088,
    hotspotGb: 30,
    deprioritizationNote: "After 50GB",
    videoQuality: "1080p",
    roamingIntl: true,
    availabilityZip: "75001",
    asOf: "2025-09-12T12:10:06.189Z",
    sourceUrl: "https://verizon.com/plans",
    perks: ["Disney+", "Hulu", "ESPN+"],
    lines: 1
  },
  {
    id: "att-unlimited-premium",
    carrier: "AT&T",
    planName: "Unlimited Premium",
    basePrice: 72.25,
    autopayDiscount: 10,
    effectiveMonthly: 62.25,
    total36mo: 2241,
    hotspotGb: 40,
    deprioritizationNote: "After 100GB",
    videoQuality: "4K",
    roamingIntl: true,
    availabilityZip: "75001",
    asOf: "2025-09-12T12:10:06.189Z",
    sourceUrl: "https://att.com/plans",
    perks: ["HBO Max", "Spotify Premium"],
    lines: 1
  },
  {
    id: "vz-unlimited-ultimate",
    carrier: "Verizon",
    planName: "Unlimited Ultimate",
    basePrice: 76.5,
    autopayDiscount: 10,
    effectiveMonthly: 66.5,
    total36mo: 2394,
    hotspotGb: 60,
    deprioritizationNote: "After 75GB",
    videoQuality: "4K",
    roamingIntl: true,
    availabilityZip: "75001",
    asOf: "2025-09-12T12:10:06.189Z",
    sourceUrl: "https://verizon.com/plans",
    perks: ["Disney+", "Hulu", "ESPN+", "Apple One"],
    lines: 1
  },
  {
    id: "tmo-magenta-max",
    carrier: "T-Mobile",
    planName: "Magenta MAX",
    basePrice: 72.25,
    autopayDiscount: 5,
    effectiveMonthly: 67.25,
    total36mo: 2421,
    hotspotGb: 40,
    deprioritizationNote: "Never",
    videoQuality: "4K",
    roamingIntl: true,
    availabilityZip: "75001",
    asOf: "2025-09-12T12:10:06.189Z",
    sourceUrl: "https://t-mobile.com/plans",
    perks: ["Netflix", "Apple TV+"],
    lines: 1
  }
]

export const mockDeals = [
  {
    "id": "galaxy-s24-ultra-att",
    "device": "Galaxy",
    "storage": "512GB",
    "headline": "Galaxy S24 Ultra - Up to $1200 off",
    "monthlyCredit": 33.33,
    "termMonths": 36,
    "totalValue": 1200,
    "eligibility": [
      "port-in",
      "trade-in"
    ],
    "cantCombineWith": [
      "other device promos"
    ],
    "finePrint": "Port-in required. Trade-in Galaxy S22 or newer.",
    "sourceUrl": "https://att.com/deals",
    "asOf": "2025-09-12T05:59:21.476Z",
    "carrier": "AT&T"
  },
  {
    "id": "iphone-15-pro-att",
    "device": "iPhone",
    "storage": "256GB",
    "headline": "iPhone 15 Pro - Up to $1000 off",
    "monthlyCredit": 27.78,
    "termMonths": 36,
    "totalValue": 1000,
    "eligibility": [
      "port-in",
      "trade-in"
    ],
    "cantCombineWith": [
      "other device promos"
    ],
    "finePrint": "Port-in from eligible carrier required. Trade-in iPhone 13 or newer.",
    "sourceUrl": "https://att.com/deals",
    "asOf": "2025-09-12T05:59:21.476Z",
    "carrier": "AT&T"
  },
  {
    "id": "galaxy-z-fold-tmo",
    "device": "Galaxy",
    "storage": "256GB",
    "headline": "Galaxy Z Fold 5 - Up to $1000 off",
    "monthlyCredit": 41.67,
    "termMonths": 24,
    "totalValue": 1000,
    "eligibility": [
      "trade-in"
    ],
    "stacksWith": [
      "any unlimited plan"
    ],
    "finePrint": "Trade-in any Galaxy phone in good condition.",
    "sourceUrl": "https://t-mobile.com/deals",
    "asOf": "2025-09-12T05:59:21.476Z",
    "carrier": "T-Mobile"
  },
  {
    "id": "iphone-15-vz",
    "device": "iPhone",
    "storage": "128GB",
    "headline": "iPhone 15 - Up to $800 off",
    "monthlyCredit": 22.22,
    "termMonths": 36,
    "totalValue": 800,
    "eligibility": [
      "new line",
      "trade-in"
    ],
    "stacksWith": [
      "autopay discount"
    ],
    "finePrint": "Requires trade-in of iPhone 12 or newer in good condition",
    "sourceUrl": "https://verizon.com/deals",
    "asOf": "2025-09-12T05:59:21.476Z",
    "carrier": "Verizon"
  },
  {
    "id": "galaxy-s24-vz",
    "device": "Galaxy",
    "storage": "256GB",
    "headline": "Galaxy S24 - Up to $700 off",
    "monthlyCredit": 19.44,
    "termMonths": 36,
    "totalValue": 700,
    "eligibility": [
      "trade-in",
      "autopay"
    ],
    "stacksWith": [
      "unlimited plus plan"
    ],
    "finePrint": "Trade-in Galaxy S21 or newer. Autopay required.",
    "sourceUrl": "https://verizon.com/deals",
    "asOf": "2025-09-12T05:59:21.476Z",
    "carrier": "Verizon"
  },
  {
    "id": "iphone-14-tmo",
    "device": "iPhone",
    "storage": "128GB",
    "headline": "iPhone 14 - Free with trade-in",
    "monthlyCredit": 22.22,
    "termMonths": 24,
    "totalValue": 533,
    "eligibility": [
      "trade-in",
      "new line"
    ],
    "stacksWith": [
      "magenta max plan"
    ],
    "finePrint": "Trade-in iPhone 11 or newer. Must be on Magenta MAX plan.",
    "sourceUrl": "https://t-mobile.com/deals",
    "asOf": "2025-09-12T05:59:21.476Z",
    "carrier": "T-Mobile"
  }
];

export const quickQuestions = [
  'What is the best iPhone deal on Verizon?',
  'How do AT&T unlimited plans compare?',
  'What is the most popular T-Mobile plan?',
];

export const priceData = [
  { month: "Jan", verizon: 78, att: 75, tmobile: 80 },
  { month: "Feb", verizon: 72, att: 74, tmobile: 76 },
  { month: "Mar", verizon: 70, att: 73, tmobile: 74 },
  { month: "Apr", verizon: 71, att: 70, tmobile: 72 },
  { month: "May", verizon: 72, att: 68, tmobile: 71 },
  { month: "Jun", verizon: 70, att: 66, tmobile: 69 },
];

export const promoData = [
  { week: "Week 1", count: 5 },
  { week: "Week 2", count: 8 },
  { week: "Week 3", count: 6 },
  { week: "Week 4", count: 10 },
];

export const valueData = [
  { gb: 10, price: 40, carrier: "AT&T" },
  { gb: 15, price: 55, carrier: "T-Mobile" },
  { gb: 20, price: 60, carrier: "Verizon" },
  { gb: 25, price: 70, carrier: "AT&T" },
  { gb: 30, price: 75, carrier: "T-Mobile" },
  { gb: 35, price: 85, carrier: "Verizon" },
];

export const mockChatResponse = {
  narration:
    "T-Mobile offers a variety of plans and the latest iPhone 16 models in Chicago, Illinois, with a significant promotion that can provide up to $830 off on new lines and trade-ins. The iPhone 16 Plus and iPhone 16e are available in multiple storage options.",
  data: [
    "T-Mobile's plan pricing ranges from $60 to $120 per month for a single line, with multi-line options offering discounts.",
    "The iPhone 16 Plus is priced at $829.99, while the iPhone 16e starts at $699.99 for the 256GB model and goes up to $899.99 for the 512GB model.",
    "A promotional deal offers up to $830 off on most plans with a new voice line and eligible trade-in, potentially covering the full cost of an iPhone 16e.",
    "The T-Mobile Essentials plan is priced at $70/month for a single line, scaling up to $210/month for five lines.",
    "The T-Mobile Connect plan is the most expensive, starting at $120/month for a single line and reaching up to $360/month for five lines.",
    "All mentioned devices and plans are specifically available in Chicago, Illinois (ZIP: 60629).",
    "The promotion's applicability depends on the plan chosen and requires adding a new voice line along with an eligible trade-in.",
  ],
  details: [
    {
      type: "deal",
      carrier: "T-Mobile",
      name: "Up to $830 off with new voice line & trade on most plans",
      price: "$830 off",
      location: "Chicago, Illinois (ZIP: 60629)",
      features: ["$830 discount"],
      conditions: [
        "Requires adding a new voice line",
        "Eligible trade-in required",
      ],
      validity: "",
    },
    {
      type: "device",
      carrier: "T-Mobile",
      name: "iPhone 16 Plus",
      price: "$829.99",
      location: "",
      features: ["128GB storage", "Colors: Pink, Black"],
      conditions: [],
      validity: "",
    },
    {
      type: "device",
      carrier: "T-Mobile",
      name: "iPhone 16e",
      price: "$699.99 - $899.99",
      location: "",
      features: ["256GB or 512GB storage", "Colors: Black, White"],
      conditions: [],
      validity: "",
    },
  ],
};
