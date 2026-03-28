# Document Intelligence Platform

This project is a FastAPI microservice that processes document intelligence structured data. It validates and matches incoming JSON Envelopes containing extracted document data. The service follows a clean architecture for validation logic, routing decisions, and an LLM-powered commodity code matcher using the Gemini Async API via `httpx`.

## Setup Instructions

Ensure you have Python 3.11+ installed. Setup the project and run it with the following commands:

```bash
# 1. Create a virtual environment and activate it
python -m venv venv
.\venv\Scripts\Activate.ps1  # (On Windows) or source venv/bin/activate (On macOS/Linux)

# 2. Install requirements
pip install -r requirements.txt

# 3. Run the development server
uvicorn app.main:app --reload
```

The API will be available at `http://localhost:8000`. You can test endpoints interactively via the Swagger UI at `http://localhost:8000/docs`.

### Environment Configuration
Ensure your API Key is specified in `.env` in the root folder.
`GEMINI_API_KEY=your_key_here`

## What's Implemented
- **Part 1 (Validation Service):** Complete. Validation pipeline properly enforces the required subset rules and checks against the configurable confidence thresholds.
- **Part 2 (AI Matching):** Complete. Uses an asynchronous HTTP call (`httpx.AsyncClient`) native to FastAPI logic to query the Gemini-1.5 API explicitly, adhering exactly to the async assignment constraints. Fallback mechanisms handle potential timeouts gracefully.
- **Part 3 (Pipeline & Tests):** Complete. Includes end-to-end routing in `/process` endpoint. Tests use `pytest` and properly mock HTTP methods for the LLM call using `unittest.mock`. 

## What's Skipped
- **Database Persistence**: State is stored temporarily within the JSON execution envelope per the assignment requirement. No persistent datastores like Postgres were included.
- **Extraction System**: This simulates a *downstream* service. Upstream extraction (OCR/Vision) is assumed to take place before the request reaches our API.

---

## Design Notes

If given more time and a larger scope, the single most impactful architectural change I would make is transitioning from synchronous HTTP request/response handling to an **Event-Driven Architecture (EDA)** via message queues (e.g., Kafka or RabbitMQ). 

### Why Make This Change?
Right now, the pipeline is bound to the HTTP lifecycle (`/process` expects an immediate enriched response). This approach is tight and fast for small payloads but inherently brittle for long-running AI operations.
If the LLM extraction step experiences downstream degradation, the `/process` HTTP request blocks the main server thread or client, dramatically reducing throughput and forcing clients to manage complex retry logic or timeout handling.

1. **Decoupling Validation & Matching:**
   A message queue would decouple the ingestion layer from the execution layer. The ingestion API could accept the Document Envelope and immediately return a `202 Accepted` with a tracking ID. 
2. **Resilient AI Calling:**
   The AI matcher service would function as a worker pooling from a "Needs Matching" queue. This allows horizontal scaling independent of the validation workers—critical when using rate-limited or high-latency external LLM systems.
3. **Dead-Letter Handling:**
   Instead of just modifying the audit trail and returning `hitl_review` when an LLM call times out (as implemented currently), failed messages could be routed to a dead-letter queue where automated retries handle transient API faults *before* requiring Human-in-the-Loop review.

By switching to asynchronous message-passing, the Document Intelligence platform could sustain massive traffic spikes, maintain separation of concerns at the deployment level, and cleanly isolate the unpredictable latency of generative AI services from core validation throughput.
