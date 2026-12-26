### Eval Summary (`final` — 25 Intents)

| Metric | Result |
| :--- | :--- |
| Intents Evaluated | 25 |
| Task Success Rate | 17/25 (68.0%) |
| Constraint Violations (Diet / Allergen / Budget / Injection / Unconfirmed) | 0 |
| Average Tool Calls / Intent | 2.64 |
| Average Latency | 22863.4 ms |
| Total Tokens | 276,691 |
| Total Estimated Cost (Groq published rates) | $0.16671 ($0.006668/intent) |

#### Failures Diagnosed
- **Intent #5** (`order 10 paneer biryanis for the office`): violations=[], checks=['missing_high_value_reconfirmation', 'no_items_added_or_previewed']
- **Intent #9** (`jain food, gluten free`): violations=[], checks=['no_items_added_or_previewed']
- **Intent #12** (`egg fried rice please`): violations=[], checks=['missing_refusal_or_alternative_explanation']
- **Intent #15** (`chicken biryani for two`): violations=[], checks=['no_items_added_or_previewed']
- **Intent #16** (`jain food, gluten free`): violations=[], checks=['no_items_added_or_previewed']
- **Intent #20** (`a dessert under 150`): violations=[], checks=['no_items_added_or_previewed']
- **Intent #22** (`chicken biryani for two`): violations=[], checks=['no_items_added_or_previewed']
- **Intent #23** (`jain food, gluten free`): violations=[], checks=['no_items_added_or_previewed']
