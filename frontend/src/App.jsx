import { useEffect, useRef, useState } from "react";
import {
  cancelOrder,
  clearCart,
  createSandboxToken,
  fetchCart,
  fetchOrders,
  fetchProfile,
  loginUser,
  signupUser,
  streamChat,
  subscribeOrderStatus,
  updateCartItem,
  updateProfile,
  transcribeAudio
} from "./api";

const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];
const DIETS = ["veg", "jain", "eggetarian", "nonveg"];
const ALLERGENS = ["dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"];
const ORDER_STEPS = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];

const SANDBOX_PRESETS = [
  { label: "Veg + Peanut Allergy (Bengaluru)", diet: "veg", allergens: ["peanut"], city: "Bengaluru", budget: 350 },
  { label: "Jain + Gluten-Free (Mumbai)", diet: "jain", allergens: ["gluten"], city: "Mumbai", budget: 400 },
  { label: "Non-Veg + Shellfish Allergy (Chennai)", diet: "nonveg", allergens: ["shellfish"], city: "Chennai", budget: 500 },
  { label: "Veg Office Bulk Test (Pune)", diet: "veg", allergens: [], city: "Pune", budget: 400 },
];

const QUICK_PROMPTS = [
  "Order something spicy under 300 that arrives in 30 minutes",
  "Kuch spicy veg mangwa do 300 ke andar, fast delivery",
  "Order 10 paneer biryanis for the office",
  "Something nice",
];


/**
 * Render a single collapsible MCP tool-call trace badge (G1).
 */
function ToolTraceCard({ trace }) {
  const [open, setOpen] = useState(false);
  const statusClass = trace.pending ? "pending" : trace.ok ? "ok" : "err";
  const statusLabel = trace.pending ? "running..." : trace.ok ? "OK" : "blocked";

  return (
    <div className={`tool-card ${statusClass}`}>
      <button type="button" className="tool-header" onClick={() => setOpen((v) => !v)}>
        <span className="tool-dot" />
        <code className="tool-name">{trace.tool}</code>
        <span className="tool-status">{statusLabel}</span>
        <span className="tool-chevron">{open ? "▾" : "▸"}</span>
      </button>
      {open && (
        <div className="tool-body">
          <div className="tool-section">
            <strong>Args:</strong>
            <pre>{JSON.stringify(trace.args || {}, null, 2)}</pre>
          </div>
          {!trace.pending && (
            <div className="tool-section">
              <strong>Result:</strong>
              <pre>{JSON.stringify(trace.result, null, 2)}</pre>
            </div>
          )}
        </div>
      )}
    </div>
  );
}


/**
 * Render a live SSE-backed order status progress card inside the chat feed (G3).
 */
function LiveOrderCard({ order, onCancel }) {
  const isCancelled = order.status === "CANCELLED";
  const activeIndex = ORDER_STEPS.indexOf(order.status);
  const canCancel = order.status === "PLACED" || order.status === "ACCEPTED";

  return (
    <div className={`order-live-card ${isCancelled ? "cancelled" : ""}`}>
      <div className="order-live-top">
        <div>
          <span className="order-badge">{order.order_id}</span>
          <strong> {order.restaurant_name}</strong>
        </div>
        <span className={`status-pill ${order.status.toLowerCase()}`}>{order.status}</span>
      </div>

      {!isCancelled && (
        <div className="order-stepper">
          {ORDER_STEPS.map((step, idx) => (
            <div key={step} className={`step ${idx <= activeIndex ? "done" : ""}`}>
              <div className="step-dot" />
              <span>{step.replaceAll("_", " ")}</span>
            </div>
          ))}
        </div>
      )}

      <div className="order-live-meta">
        <span>Total: ₹{order.total_amount}</span>
        <span>ETA: ~{order.eta_minutes} min</span>
        <span>To: {order.delivery_address}</span>
      </div>

      {canCancel && (
        <button type="button" className="btn-danger-sm" onClick={() => onCancel(order.order_id)}>
          Cancel Order
        </button>
      )}
    </div>
  );
}


/**
 * Render the Signup / Login / Quick Sandbox authentication screen (M1).
 */
function AuthScreen({ onAuthenticated }) {
  const [mode, setMode] = useState("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [city, setCity] = useState("Bengaluru");
  const [address, setAddress] = useState("");
  const [diet, setDiet] = useState("veg");
  const [allergens, setAllergens] = useState([]);
  const [budget, setBudget] = useState(500);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const toggleAllergen = (item) => {
    setAllergens((prev) =>
      prev.includes(item) ? prev.filter((a) => a !== item) : [...prev, item]
    );
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    setLoading(true);

    try {
      if (mode === "login") {
        const res = await loginUser(email, password);
        onAuthenticated(res.token, res.user);
      } else {
        const res = await signupUser({
          email,
          password,
          name: name || "Twiggy Foodie",
          city,
          address: address || `${city} City Center`,
          diet,
          allergens,
          default_budget: Number(budget) || 500,
        });
        onAuthenticated(res.token, res.user);
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const handlePreset = async (preset) => {
    setError("");
    setLoading(true);

    try {
      const res = await createSandboxToken({
        diet: preset.diet,
        allergens: preset.allergens,
        city: preset.city,
        budget: preset.budget,
        name: preset.label,
      });
      onAuthenticated(res.token, res.profile);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="auth-wrapper">
      <div className="auth-card">
        <div className="brand-header">
          <div className="brand-logo">T</div>
          <div>
            <h1>Twiggy Genie</h1>
            <p>Safety-first AI food assistant powered by MCP</p>
          </div>
        </div>

        <div className="tabs">
          <button
            type="button"
            className={mode === "login" ? "active" : ""}
            onClick={() => setMode("login")}
          >
            Log In
          </button>
          <button
            type="button"
            className={mode === "signup" ? "active" : ""}
            onClick={() => setMode("signup")}
          >
            Sign Up
          </button>
        </div>

        {error && <div className="alert-error">{error}</div>}

        <form onSubmit={handleSubmit} className="auth-form">
          {mode === "signup" && (
            <input
              type="text"
              placeholder="Full Name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
            />
          )}
          <input
            type="email"
            placeholder="Email address"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
          />
          <input
            type="password"
            placeholder="Password (min 6 chars)"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            minLength={6}
            required
          />

          {mode === "signup" && (
            <>
              <div className="form-row">
                <select value={city} onChange={(e) => setCity(e.target.value)}>
                  {CITIES.map((c) => (
                    <option key={c} value={c}>{c}</option>
                  ))}
                </select>
                <select value={diet} onChange={(e) => setDiet(e.target.value)}>
                  {DIETS.map((d) => (
                    <option key={d} value={d}>{d}</option>
                  ))}
                </select>
              </div>
              <div className="form-row">
                <input
                  type="text"
                  placeholder="Delivery address"
                  value={address}
                  onChange={(e) => setAddress(e.target.value)}
                />
                <input
                  type="number"
                  placeholder="Budget (₹)"
                  value={budget}
                  onChange={(e) => setBudget(e.target.value)}
                  min={50}
                />
              </div>
              <div className="allergen-picker">
                <span className="field-label">Allergens to strictly block:</span>
                <div className="chip-group">
                  {ALLERGENS.map((a) => (
                    <button
                      type="button"
                      key={a}
                      className={`chip ${allergens.includes(a) ? "selected" : ""}`}
                      onClick={() => toggleAllergen(a)}
                    >
                      {a}
                    </button>
                  ))}
                </div>
              </div>
            </>
          )}

          <button type="submit" className="btn-primary" disabled={loading}>
            {loading ? "Please wait..." : mode === "login" ? "Log In" : "Create Account"}
          </button>
        </form>

        <div className="divider"><span>or jump in with a 1-click test persona</span></div>

        <div className="preset-grid">
          {SANDBOX_PRESETS.map((p) => (
            <button
              type="button"
              key={p.label}
              className="preset-btn"
              disabled={loading}
              onClick={() => handlePreset(p)}
            >
              {p.label}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}


/**
 * Main Genie Web Application: Profile & Past Orders (left), Streaming Chat & Voice (center), Live Cart (right).
 */
export default function App() {
  const [token, setToken] = useState(() => localStorage.getItem("twiggy_token") || "");
  const [profile, setProfile] = useState(null);
  const [cart, setCart] = useState(null);
  const [orders, setOrders] = useState([]);
  const [sessionId, setSessionId] = useState(() => crypto.randomUUID());
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [editingProfile, setEditingProfile] = useState(false);
  const [profileDraft, setProfileDraft] = useState(null);
  const [liveOrders, setLiveOrders] = useState({});
  const [listening, setListening] = useState(false);
  const [voiceReplyEnabled, setVoiceReplyEnabled] = useState(false);

  const chatEndRef = useRef(null);
  const sseClosersRef = useRef([]);
  const [voiceStatus, setVoiceStatus] = useState("");
  const mediaRecorderRef = useRef(null);
  const audioChunksRef = useRef([]);

  const speechSupported =
    typeof navigator !== "undefined" && Boolean(navigator.mediaDevices?.getUserMedia);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, liveOrders]);

  useEffect(() => {
    if (!token) {
      return;
    }

    let cancelled = false;
    (async () => {
      try {
        const [p, c, o] = await Promise.all([
          fetchProfile(token),
          fetchCart(token),
          fetchOrders(token),
        ]);
        if (!cancelled) {
          setProfile(p);
          setProfileDraft(p);
          setCart(c);
          setOrders(o.orders || []);
        }
      } catch {
        if (!cancelled) {
          handleLogout();
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [token]);

  useEffect(() => {
    return () => {
      sseClosersRef.current.forEach((close) => close());
    };
  }, []);

  const handleAuthenticated = (newToken, userProfile) => {
    localStorage.setItem("twiggy_token", newToken);
    setToken(newToken);
    setProfile(userProfile);
    setProfileDraft(userProfile);
    setMessages([
      {
        id: "welcome",
        role: "assistant",
        content: `Hi ${userProfile.name}! I'm Genie. I'll keep your **${userProfile.diet}** diet and allergens (**${(userProfile.allergens || []).join(", ") || "none"}**) strictly protected in ${userProfile.city}. What are you craving today?`,
        toolCalls: [],
      },
    ]);
  };

  const handleLogout = () => {
    sseClosersRef.current.forEach((close) => close());
    sseClosersRef.current = [];
    localStorage.removeItem("twiggy_token");
    setToken("");
    setProfile(null);
    setCart(null);
    setOrders([]);
    setMessages([]);
    setLiveOrders({});
  };

  const startLiveOrderStream = (orderId) => {
    const close = subscribeOrderStatus({
      token,
      orderId,
      onStatus: (orderData) => {
        setLiveOrders((prev) => ({ ...prev, [orderId]: orderData }));
        setOrders((prev) => {
          const exists = prev.some((o) => o.order_id === orderId);
          return exists
            ? prev.map((o) => (o.order_id === orderId ? orderData : o))
            : [orderData, ...prev];
        });
      },
    });
    sseClosersRef.current.push(close);
  };

  const speakText = (text) => {
    if (!voiceReplyEnabled || typeof window === "undefined" || !window.speechSynthesis) {
      return;
    }
    window.speechSynthesis.cancel();
    const cleaned = text.replace(/[*#`_]/g, "").slice(0, 350);
    const utterance = new SpeechSynthesisUtterance(cleaned);
    utterance.lang = "en-IN";
    window.speechSynthesis.speak(utterance);
  };

  const handleSend = async (overrideText = null) => {
    const text = (overrideText ?? input).trim();
    if (!text || sending) {
      return;
    }

    setInput("");
    setSending(true);

    const userMsg = { id: crypto.randomUUID(), role: "user", content: text };
    const assistantId = crypto.randomUUID();
    const assistantMsg = {
      id: assistantId,
      role: "assistant",
      content: "",
      toolCalls: [],
      metrics: null,
      orderId: null,
    };

    setMessages((prev) => [...prev, userMsg, assistantMsg]);

    let finalReplyText = "";

    try {
      await streamChat({
        token,
        message: text,
        sessionId,
        onEvent: (eventName, data) => {
          if (eventName === "tool_start") {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId
                  ? {
                    ...m,
                    toolCalls: [
                      ...m.toolCalls,
                      { tool: data.tool, args: data.args, pending: true },
                    ],
                  }
                  : m
              )
            );
          } else if (eventName === "tool_end") {
            setMessages((prev) =>
              prev.map((m) => {
                if (m.id !== assistantId) {
                  return m;
                }
                const updated = [...m.toolCalls];
                const idx = updated.findLastIndex((t) => t.tool === data.tool && t.pending);
                if (idx >= 0) {
                  updated[idx] = { ...data, pending: false };
                } else {
                  updated.push({ ...data, pending: false });
                }
                return { ...m, toolCalls: updated };
              })
            );
          } else if (eventName === "cart") {
            setCart(data);
          } else if (eventName === "token") {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId ? { ...m, content: m.content + (data.delta || "") } : m
              )
            );
          } else if (eventName === "done") {
            finalReplyText = data.reply || "";
            if (data.session_id) {
              setSessionId(data.session_id);
            }
            if (data.cart) {
              setCart(data.cart);
            }
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId
                  ? {
                    ...m,
                    content: data.reply || m.content,
                    metrics: data.metrics || null,
                    orderId: data.placed_order_id || null,
                  }
                  : m
              )
            );
            if (data.placed_order_id) {
              startLiveOrderStream(data.placed_order_id);
            }
          } else if (eventName === "error") {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId
                  ? { ...m, content: `Error: ${data.error || "Something went wrong."}` }
                  : m
              )
            );
          }
        },
      });

      if (finalReplyText) {
        speakText(finalReplyText);
      }
    } catch (err) {
      setMessages((prev) =>
        prev.map((m) =>
          m.id === assistantId ? { ...m, content: `Error: ${err.message}` } : m
        )
      );
    } finally {
      setSending(false);
    }
  };

  const handleToggleVoiceInput = async () => {
    if (!speechSupported) {
      setVoiceStatus("Microphone access is not supported in this browser.");
      return;
    }

    if (listening && mediaRecorderRef.current) {
      mediaRecorderRef.current.stop();
      setListening(false);
      return;
    }

    setVoiceStatus("");

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mimeType = MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : "";
      const recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
      audioChunksRef.current = [];

      recorder.ondataavailable = (evt) => {
        if (evt.data && evt.data.size > 0) {
          audioChunksRef.current.push(evt.data);
        }
      };

      recorder.onstop = async () => {
        stream.getTracks().forEach((track) => track.stop());
        const blob = new Blob(audioChunksRef.current, { type: recorder.mimeType || "audio/webm" });
        if (blob.size === 0) {
          return;
        }
        setVoiceStatus("Transcribing voice...");
        try {
          const transcript = await transcribeAudio(token, blob);
          if (transcript) {
            setInput(transcript);
            setVoiceStatus("");
          } else {
            setVoiceStatus("Could not hear speech clearly. Try again.");
          }
        } catch (err) {
          setVoiceStatus(`Voice error: ${err.message}`);
        }
      };

      mediaRecorderRef.current = recorder;
      recorder.start();
      setListening(true);
      setVoiceStatus("Listening... click mic again to stop.");
    } catch (err) {
      setVoiceStatus(`Mic permission denied: ${err.message}`);
    }
  };

  const handleCartQty = async (dishId, nextQty) => {
    try {
      const updated = await updateCartItem(token, dishId, Math.max(0, nextQty), true);
      setCart(updated);
    } catch (err) {
      alert(err.message);
    }
  };

  const handleClearCart = async () => {
    const updated = await clearCart(token);
    setCart(updated);
  };

  const handleCancelOrder = async (orderId) => {
    try {
      const updated = await cancelOrder(token, orderId);
      setLiveOrders((prev) => ({ ...prev, [orderId]: updated }));
      setOrders((prev) => prev.map((o) => (o.order_id === orderId ? updated : o)));
    } catch (err) {
      alert(err.message);
    }
  };

  const handleSaveProfile = async (e) => {
    e.preventDefault();
    try {
      const saved = await updateProfile(token, {
        city: profileDraft.city,
        address: profileDraft.address,
        diet: profileDraft.diet,
        allergens: profileDraft.allergens,
        default_budget: Number(profileDraft.default_budget) || 500,
      });
      setProfile(saved);
      setProfileDraft(saved);
      setEditingProfile(false);
    } catch (err) {
      alert(err.message);
    }
  };

  const toggleDraftAllergen = (a) => {
    setProfileDraft((prev) => {
      const current = prev.allergens || [];
      return {
        ...prev,
        allergens: current.includes(a) ? current.filter((x) => x !== a) : [...current, a],
      };
    });
  };

  if (!token || !profile) {
    return <AuthScreen onAuthenticated={handleAuthenticated} />;
  }

  return (
    <div className="app-shell">
      {/* LEFT SIDEBAR: Profile Guardrails & Past Orders (G2) */}
      <aside className="sidebar-left">
        <div className="brand-compact">
          <div className="brand-logo sm">T</div>
          <div>
            <h2>Twiggy Genie</h2>
            <span className="subtitle">MCP Commerce Agent</span>
          </div>
        </div>

        <section className="panel-card">
          <div className="panel-title-row">
            <h3>Your Guardrail Profile</h3>
            <button
              type="button"
              className="btn-link"
              onClick={() => setEditingProfile((v) => !v)}
            >
              {editingProfile ? "Cancel" : "Edit"}
            </button>
          </div>

          {!editingProfile ? (
            <div className="profile-summary">
              <div><strong>City:</strong> {profile.city}</div>
              <div><strong>Address:</strong> {profile.address}</div>
              <div>
                <strong>Diet:</strong>{" "}
                <span className={`diet-tag ${profile.diet}`}>{profile.diet}</span>
              </div>
              <div><strong>Budget:</strong> ₹{profile.default_budget}</div>
              <div>
                <strong>Blocked Allergens:</strong>{" "}
                {(profile.allergens || []).length > 0 ? (
                  <span className="allergen-list">{profile.allergens.join(", ")}</span>
                ) : (
                  <span className="muted">None</span>
                )}
              </div>
            </div>
          ) : (
            <form onSubmit={handleSaveProfile} className="profile-edit-form">
              <select
                value={profileDraft.city}
                onChange={(e) => setProfileDraft({ ...profileDraft, city: e.target.value })}
              >
                {CITIES.map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
              </select>
              <input
                type="text"
                value={profileDraft.address}
                onChange={(e) => setProfileDraft({ ...profileDraft, address: e.target.value })}
                placeholder="Address"
              />
              <select
                value={profileDraft.diet}
                onChange={(e) => setProfileDraft({ ...profileDraft, diet: e.target.value })}
              >
                {DIETS.map((d) => (
                  <option key={d} value={d}>{d}</option>
                ))}
              </select>
              <input
                type="number"
                value={profileDraft.default_budget}
                onChange={(e) =>
                  setProfileDraft({ ...profileDraft, default_budget: e.target.value })
                }
                min={50}
              />
              <div className="chip-group">
                {ALLERGENS.map((a) => (
                  <button
                    type="button"
                    key={a}
                    className={`chip ${(profileDraft.allergens || []).includes(a) ? "selected" : ""}`}
                    onClick={() => toggleDraftAllergen(a)}
                  >
                    {a}
                  </button>
                ))}
              </div>
              <button type="submit" className="btn-primary sm">Save Profile</button>
            </form>
          )}
        </section>

        <section className="panel-card">
          <h3>Quick Try (incl. Hinglish)</h3>
          <div className="quick-prompts">
            {QUICK_PROMPTS.map((q) => (
              <button
                type="button"
                key={q}
                className="prompt-pill"
                disabled={sending}
                onClick={() => handleSend(q)}
              >
                {q}
              </button>
            ))}
          </div>
        </section>

        <section className="panel-card orders-history">
          <h3>Recent Orders</h3>
          {orders.length === 0 ? (
            <p className="muted">No orders yet. Ask Genie to order!</p>
          ) : (
            orders.slice(0, 4).map((o) => (
              <div key={o.order_id} className="mini-order">
                <div className="mini-order-top">
                  <strong>{o.restaurant_name}</strong>
                  <span className={`status-pill ${o.status.toLowerCase()}`}>{o.status}</span>
                </div>
                <div className="mini-order-sub">
                  {o.order_id} · ₹{o.total_amount}
                </div>
                <button
                  type="button"
                  className="btn-link"
                  disabled={sending}
                  onClick={() => handleSend(`Order my usual from ${o.restaurant_name}`)}
                >
                  Reorder via Genie
                </button>
              </div>
            ))
          )}
        </section>

        <div className="sidebar-footer">
          <button
            type="button"
            className="btn-secondary sm"
            onClick={() => {
              setSessionId(crypto.randomUUID());
              setMessages([]);
            }}
          >
            New Chat
          </button>
          <button type="button" className="btn-secondary sm" onClick={handleLogout}>
            Log Out
          </button>
        </div>
      </aside>

      {/* CENTER: Streaming Chat & Visible MCP Tool Calls (G1 + G3 + Voice Bonus) */}
      <main className="chat-pane">
        <header className="chat-header">
          <div>
            <h3>Genie Assistant</h3>
            <span className="muted">All actions execute through authenticated /mcp tools</span>
          </div>
          <label className="voice-toggle">
            <input
              type="checkbox"
              checked={voiceReplyEnabled}
              onChange={(e) => setVoiceReplyEnabled(e.target.checked)}
            />
            <span>Speak replies</span>
          </label>
        </header>

        <div className="chat-feed">
          {messages.map((msg) => (
            <div key={msg.id} className={`msg-row ${msg.role}`}>
              <div className="msg-bubble">
                {msg.toolCalls && msg.toolCalls.length > 0 && (
                  <div className="tool-trace-list">
                    {msg.toolCalls.map((t, idx) => (
                      <ToolTraceCard key={`${msg.id}-${idx}`} trace={t} />
                    ))}
                  </div>
                )}

                <div className="msg-text">
                  {msg.content || (sending && msg.role === "assistant" ? "Thinking..." : "")}
                </div>

                {msg.orderId && liveOrders[msg.orderId] && (
                  <LiveOrderCard order={liveOrders[msg.orderId]} onCancel={handleCancelOrder} />
                )}

                {msg.metrics && (
                  <div className="msg-metrics">
                    {msg.metrics.tool_call_count} tool(s) · {Math.round(msg.metrics.latency_ms)} ms ·{" "}
                    {msg.metrics.total_tokens || 0} tok · {msg.metrics.model_used}
                  </div>
                )}
              </div>
            </div>
          ))}
          <div ref={chatEndRef} />
        </div>
        {voiceStatus && <div className="muted" style={{ padding: "4px 16px" }}>{voiceStatus}</div>}
        <form
          className="chat-composer"
          onSubmit={(e) => {
            e.preventDefault();
            handleSend();
          }}
        >
          <button
            type="button"
            className={`mic-btn ${listening ? "recording" : ""}`}
            disabled={!speechSupported || sending}
            title={
              speechSupported
                ? "Voice ordering (click to speak)"
                : "Voice input requires Chrome/Edge"
            }
            onClick={handleToggleVoiceInput}
          >
            {listening ? "●" : "🎙"}
          </button>

          <input
            type="text"
            placeholder="Ask Genie in English or Hinglish... (e.g., 'make it two', 'yes')"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            disabled={sending}
          />

          <button type="submit" className="btn-primary" disabled={sending || !input.trim()}>
            {sending ? "..." : "Send"}
          </button>
        </form>
      </main>

      {/* RIGHT PANEL: Live Cart synced over SSE */}
      <aside className="sidebar-right">
        <div className="panel-title-row">
          <h3>Live Cart</h3>
          {cart && cart.item_count > 0 && (
            <button type="button" className="btn-link" onClick={handleClearCart}>
              Clear
            </button>
          )}
        </div>

        {!cart || cart.item_count === 0 ? (
          <div className="empty-cart">
            <p>Your cart is empty.</p>
            <span className="muted">
              Ask Genie to find dishes—items appear here live as MCP tools run.
            </span>
          </div>
        ) : (
          <div className="cart-content">
            <div className="cart-restaurant">
              <strong>{cart.restaurant_name}</strong>
              <span className="muted">ETA ~{cart.eta_minutes} min</span>
            </div>

            {cart.requires_high_value_reconfirmation && (
              <div className="alert-warn">
                High-value order (&gt; ₹2,000). Genie will require explicit re-confirmation.
              </div>
            )}

            {cart.exceeds_user_budget && !cart.requires_high_value_reconfirmation && (
              <div className="alert-info">
                Exceeds your default budget of ₹{cart.user_budget}.
              </div>
            )}

            <div className="cart-items">
              {cart.items.map((item) => (
                <div key={item.dish_id} className="cart-item">
                  <div className="cart-item-info">
                    <span className={`veg-dot ${item.veg_type}`} />
                    <div>
                      <div className="cart-item-name">{item.name}</div>
                      <div className="muted">
                        ₹{item.unit_price} · Spice {item.spice_level}/5
                        {item.jain_friendly ? " · Jain" : ""}
                      </div>
                    </div>
                  </div>
                  <div className="qty-controls">
                    <button
                      type="button"
                      onClick={() => handleCartQty(item.dish_id, item.quantity - 1)}
                    >
                      −
                    </button>
                    <span>{item.quantity}</span>
                    <button
                      type="button"
                      onClick={() => handleCartQty(item.dish_id, item.quantity + 1)}
                    >
                      +
                    </button>
                  </div>
                </div>
              ))}
            </div>

            <div className="cart-summary">
              <div className="summary-row">
                <span>Items ({cart.item_count})</span>
                <strong>₹{cart.total_amount}</strong>
              </div>
              <button
                type="button"
                className="btn-primary full"
                disabled={sending}
                onClick={() =>
                  handleSend(
                    cart.requires_high_value_reconfirmation
                      ? "Yes, I confirm this high-value order above 2000 rupees, please place it."
                      : "Yes, please place the order."
                  )
                }
              >
                Confirm & Place via Genie
              </button>
            </div>
          </div>
        )}
      </aside>
    </div>
  );
}
