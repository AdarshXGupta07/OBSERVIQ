"""
Trace a Groq call with ObservIQ.

Set these before running:

    export GROQ_API_KEY=gsk_...
    export OBSERVIQ_API_KEY=oiq_...
    export OBSERVIQ_URL=http://localhost:8000
"""

import os
import sys

from groq import Groq

from observiq_sdk import ObservIQ

groq_key = os.environ.get("GROQ_API_KEY")
observiq_key = os.environ.get("OBSERVIQ_API_KEY")

if not groq_key or not observiq_key:
    sys.exit("Set GROQ_API_KEY and OBSERVIQ_API_KEY first — see the docstring above.")

groq_client = Groq(api_key=groq_key)

oiq = ObservIQ(
    api_key=observiq_key,
    base_url=os.environ.get("OBSERVIQ_URL", "http://localhost:8000"),
)

# Wrap the provider's method — the call site below doesn't change.
traced_create = oiq.trace(
    groq_client.chat.completions.create,
    feature_name="demo",
    user_identifier="user_001",
)

response = traced_create(
    model="llama-3.3-70b-versatile",
    messages=[{"role": "user", "content": "Explain observability in one sentence."}],
    max_tokens=100,
)

print(response.choices[0].message.content)

# This script exits immediately, so wait for the background worker to
# deliver the trace. Long-running servers don't need this.
oiq.flush()
print("Trace sent to ObservIQ.")
