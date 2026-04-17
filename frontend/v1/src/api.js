const BASE_URL = process.env.REACT_APP_API_URL || 'http://localhost:8000';

const makeRequest = async (url, method = 'GET', body = null) => {
  try {
    const config = {
      method,
      headers: {
        'Content-Type': 'application/json',
      },
    };

    if (body) {
      config.body = JSON.stringify(body);
    }

    const res = await fetch(`${BASE_URL}${url}`, config);

    if (!res.ok) {
      // Try to get error details from response
      const errorData = await res.json().catch(() => null);
      if (errorData && errorData.detail) {
        throw new Error(errorData.detail);
      }
      throw new Error(`Server error: ${res.status}`);
    }

    return res.json();
  } catch (err) {
    console.error('API Error:', err);
    throw err; // Preserve the original error
  }
};

// API object with all endpoints
export const api = {
  // Generic HTTP methods
  get: (url) => makeRequest(url),
  put: (url, data) => makeRequest(url, 'PUT', data),
  post: (url, data) => makeRequest(url, 'POST', data),
};

// Individual function exports for backward compatibility
export async function askOpenAI(messages) {
  try {
    const lastUserMessage = messages.filter(m => m.role === "user").pop();
    const data = await makeRequest('/api/prompt', 'POST', {
      question: lastUserMessage.content,
    });
    return data.answer || JSON.stringify(data);
  } catch (err) {
    throw new Error('Error in askOpenAI: ' + err.message);
  }
}

export async function askSPrompt(questionText) {
  try {
    const data = await makeRequest("/api/sprompt", "POST", {
      question: questionText,
    });
    return data.answer || JSON.stringify(data);
  } catch (err) {
    console.error("Error in askSPrompt:", err);
    throw err;
  }
}

export async function getAllPlansCall(searchInput) {
  return makeRequest('/api/home/searchplans', 'POST', { searchInput });
}

export async function getComparePlans(filters) {
  return makeRequest('/api/home/compareplans', 'POST', filters);
}

export async function getPlansCall() {
  return makeRequest('/api/compare/plans');
}

export async function getDealsCall(filters) {
  return makeRequest('/api/home/get_deals', 'POST', filters);
}

export async function getDevicesCall(filters) {
  return makeRequest('/api/home/get_device', 'POST', filters);
}

export async function getPromoActivityCall(payload) {
  return makeRequest('/api/insights/promo-activity', 'POST', payload);
}

export async function getTopDealsCall(payload) {
  return makeRequest('/api/home/top_deals', 'POST', payload);
}