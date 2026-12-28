"""limon.daemon
------------
A background AI system agent that reacts to system events (systemd/journald).

Design principles:
  - Observation/execution (adapters/) is independent of the provider layer; the AI only diagnoses.
  - AI output never goes straight to a shell: typed actions (actions.py) -> policy (policy.py)
    -> approval (approvals.py) -> executor (executor.py).
  - The default mode is "report": nothing is applied on its own."""
