import structlog
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from app.models import Envelope
from app.services.validation import validate_envelope
from app.services.matching import match_commodity
import uuid

# Configure structlog
structlog.configure(
    processors=[
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.JSONRenderer()
    ]
)
logger = structlog.get_logger()

app = FastAPI(title="Document Intelligence Platform")

@app.middleware("http")
async def add_envelope_id_to_logs(request: Request, call_next):
    # Try to extract envelope_id from request body if possible
    # For a streaming request, reading the body in middleware can be tricky,
    # but since it's a small JSON payload, we could read it. 
    # A better approach is to rely on structlog context vars.
    structlog.contextvars.clear_contextvars()
    
    # We will let the endpoints bind the envelope_id to the context
    response = await call_next(request)
    return response

@app.get("/health")
async def health_check():
    return {
        "status": "ok",
        "service_name": "document-intelligence",
        "version": "1.0.0"
    }

@app.post("/validate", response_model=Envelope)
async def validate_endpoint(envelope: Envelope):
    structlog.contextvars.bind_contextvars(envelope_id=envelope.envelope_id)
    logger.info("Starting validation")
    enriched_envelope = validate_envelope(envelope)
    logger.info("Validation completed")
    return enriched_envelope

@app.post("/match", response_model=Envelope)
async def match_endpoint(envelope: Envelope):
    structlog.contextvars.bind_contextvars(envelope_id=envelope.envelope_id)
    logger.info("Starting matching")
    enriched_envelope = await match_commodity(envelope)
    logger.info("Matching completed")
    return enriched_envelope

@app.post("/process", response_model=Envelope)
async def process_endpoint(envelope: Envelope):
    structlog.contextvars.bind_contextvars(envelope_id=envelope.envelope_id)
    logger.info("Starting process pipeline")
    
    # Run validation
    envelope = validate_envelope(envelope)
    
    # Run matching (match_commodity handles the check internally, but we can also just call it)
    envelope = await match_commodity(envelope)
    
    logger.info("Process pipeline completed")
    return envelope
