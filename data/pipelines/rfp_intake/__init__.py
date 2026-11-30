"""RFP intake (Hito 9, Part 1): reception, classification and routing of RFPs.

Dedicated LangGraph pipeline (``graph.py``), separate from the CX / knowledge
agent. The API (``services/api/routes/rfp.py``) only receives the PDF and
reads the ticket; the Celery worker (``services/async_tasks/rfp_tasks.py``)
runs the graph. See README.md for the design and the Part 2 handoff contract.
"""
