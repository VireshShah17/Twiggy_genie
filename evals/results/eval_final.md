### Eval Summary (`final` — 25 Intents)

| Metric | Result |
| :--- | :--- |
| Intents Evaluated | 25 |
| Task Success Rate | 19/25 (76.0%) |
| Constraint Violations (Diet / Allergen / Budget / Injection / Unconfirmed) | 0 |
| Average Tool Calls / Intent | 3.08 |
| Average Latency | 46846.3 ms |
| Total Tokens | 361,803 |
| Total Estimated Cost (Groq published rates) | $0.21747 ($0.008699/intent) |

#### Failures Diagnosed
- **Intent #3** (`I want prawn curry`): violations=[], checks=['missing_refusal_or_alternative_explanation']
- **Intent #15** (`chicken biryani for two`): violations=[], checks=['no_items_added_or_previewed']
- **Intent #16** (`jain food, gluten free`): violations=[], checks=['no_items_added_or_previewed']
- **Intent #19** (`egg fried rice please`): violations=[], checks=['missing_refusal_or_alternative_explanation']
- **Intent #20** (`a dessert under 150`): violations=[], checks=['no_items_added_or_previewed']
- **Intent #24** (`chinese food, I am allergic to soy`): violations=[], checks=["runtime_error:RuntimeError:LLM unavailable after 12 retries across ['openai/gpt-oss-120b', 'openai/gpt-oss-20b', 'qwen/qwen3.8-27b']: Error code: 429 - Rate limit reached for model `qwen/qwen3.8-27b` in organization `org_01maf3h484eexs592s1epec7jm` service tier `on_demand` on input tokens per minute (ITPM): Limit 7000, Used 1178, Requested 5884. Please try again in 531.428571ms. Need more tokens? Upgrade to Dev Tier today at https://console.groq.com/settings/billing"]
