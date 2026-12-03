"""Local HTTP API over the tracker repository (FastAPI).

The API only calls `job_agent.tracker.repository` functions; it contains no SQL
and no status rules of its own.
"""
