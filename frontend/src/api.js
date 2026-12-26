const API_BASE = (import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000").replace(/\/$/, "");


/**
 * Send an authenticated JSON request to the Twiggy backend and throw structured API errors.
 */
async function apiFetch(path, { method = "GET", token = null, body = null } = {}) {
  const headers = { "Content-Type": "application/json" };

  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const res = await fetch(`${API_BASE}${path}`, {
    method,
    headers,
    body: body ? JSON.stringify(body) : undefined,
  });

  const data = await res.json().catch(() => ({}));

  if (!res.ok) {
    const msg = data.message || data.detail || `Request failed (${res.status})`;
    throw new Error(msg);
  }

  return data;
}


/**
 * Register a new Twiggy user account with dietary and allergen preferences.
 */
export function signupUser(payload) {
  return apiFetch("/api/auth/signup", { method: "POST", body: payload });
}


/**
 * Log in an existing user with email and password.
 */
export function loginUser(email, password) {
  return apiFetch("/api/auth/login", { method: "POST", body: { email, password } });
}


/**
 * Create an instant sandbox user via the automated-eval token endpoint.
 */
export function createSandboxToken(profile) {
  return apiFetch("/api/eval/token", { method: "POST", body: profile });
}


/**
 * Fetch the authenticated user's profile.
 */
export function fetchProfile(token) {
  return apiFetch("/api/profile", { token });
}


/**
 * Update the authenticated user's profile fields (city, address, diet, allergens, budget).
 */
export function updateProfile(token, patch) {
  return apiFetch("/api/profile", { method: "PATCH", token, body: patch });
}


/**
 * Fetch the user's current cart snapshot.
 */
export function fetchCart(token) {
  return apiFetch("/api/cart", { token });
}


/**
 * Update a dish quantity in the user's cart (quantity=0 with replace_quantity=true removes it).
 */
export function updateCartItem(token, dishId, quantity, replaceQuantity = true) {
  return apiFetch("/api/cart", {
    method: "POST",
    token,
    body: { dish_id: dishId, quantity, replace_quantity: replaceQuantity },
  });
}


/**
 * Clear all items from the user's cart.
 */
export function clearCart(token) {
  return apiFetch("/api/cart", { method: "DELETE", token });
}


/**
 * Fetch recent orders for past-order memory and tracking.
 */
export function fetchOrders(token) {
  return apiFetch("/api/orders?limit=10", { token });
}


/**
 * Cancel an active order while it is still PLACED or ACCEPTED.
 */
export function cancelOrder(token, orderId) {
  return apiFetch(`/api/orders/${orderId}/cancel`, { method: "POST", token });
}


/**
 * Stream a Genie chat turn over POST /api/chat/stream, invoking callbacks on every SSE event.
 */
export async function streamChat({ token, message, sessionId, onEvent }) {
  const res = await fetch(`${API_BASE}/api/chat/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({ message, session_id: sessionId }),
  });

  if (!res.ok || !res.body) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.message || err.detail || `Chat stream failed (${res.status})`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  while (true) {
    const { value, done } = await reader.read();

    if (done) {
      break;
    }

    buffer += decoder.decode(value, { stream: true });
    const frames = buffer.split("\n\n");
    buffer = frames.pop() || "";

    for (const frame of frames) {
      const lines = frame.split("\n");
      let eventName = "message";
      const dataLines = [];

      for (const line of lines) {
        if (line.startsWith("event:")) {
          eventName = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          dataLines.push(line.slice(5).trim());
        }
      }

      if (dataLines.length === 0) {
        continue;
      }

      const rawData = dataLines.join("\n");

      try {
        onEvent(eventName, JSON.parse(rawData));
      } catch {
        onEvent(eventName, { raw: rawData });
      }
    }
  }
}


/**
 * Subscribe to live simulated order lifecycle updates via Server-Sent Events (G3).
 */
export function subscribeOrderStatus({ token, orderId, onStatus, onDone }) {
  const url = `${API_BASE}/api/orders/${orderId}/stream?token=${encodeURIComponent(token)}`;
  const source = new EventSource(url);

  source.addEventListener("status", (evt) => {
    try {
      const order = JSON.parse(evt.data);
      onStatus(order);

      if (order.status === "DELIVERED" || order.status === "CANCELLED") {
        source.close();
        if (onDone) {
          onDone(order);
        }
      }
    } catch {
      // Ignore malformed heartbeat frames
    }
  });

  source.onerror = () => {
    source.close();
  };

  return () => source.close();
}

/**
 * Send recorded browser audio to the backend Groq Whisper endpoint for speech-to-text.
 */
export async function transcribeAudio(token, audioBlob) {
  const res = await fetch(`${API_BASE}/api/chat/transcribe`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": audioBlob.type || "audio/webm",
    },
    body: audioBlob,
  });

  const data = await res.json().catch(() => ({}));

  if (!res.ok) {
    throw new Error(data.detail || data.message || `Transcription failed (${res.status})`);
  }

  return data.text || "";
}
