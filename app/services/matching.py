import logging
import json
import asyncio
import httpx
from datetime import datetime, timezone
from pydantic import BaseModel, Field
from app.models import Envelope, MatchingResults, Decision, AuditEntry
from app.config import settings
from structlog import get_logger

logger = get_logger()

# In-memory mock catalog
COMMODITY_CATALOG = [
    {"hs_code": "8471.30.0100", "description": "Portable digital automatic data processing machines, weighing not more than 10 kg, consisting of at least a central processing unit, a keyboard and a display", "category": "Electronics", "restricted": False, "typical_weight_kg": 2.5},
    {"hs_code": "8517.13.0000", "description": "Smartphones", "category": "Electronics", "restricted": False, "typical_weight_kg": 0.2},
    {"hs_code": "0901.11.0000", "description": "Coffee, not roasted, not decaffeinated", "category": "Food & Beverage", "restricted": False, "typical_weight_kg": 60.0},
    {"hs_code": "3004.90.9200", "description": "Medicaments containing antibiotics, put up in measured doses or for retail sale", "category": "Pharmaceuticals", "restricted": True, "typical_weight_kg": 0.5},
    {"hs_code": "6203.42.4011", "description": "Men's or boys' trousers, bib and brace overalls, breeches and shorts, of cotton", "category": "Apparel", "restricted": False, "typical_weight_kg": 0.6},
    {"hs_code": "8703.23.0100", "description": "Motor cars and other motor vehicles principally designed for the transport of persons, with spark-ignition internal combustion reciprocating piston engine, cylinder capacity >1,500 cc to <= 3,000 cc", "category": "Vehicles", "restricted": False, "typical_weight_kg": 1500.0},
    {"hs_code": "9503.00.0000", "description": "Tricycles, scooters, pedal cars and similar wheeled toys; dolls' carriages; dolls; other toys; reduced-size models and similar recreational models, working or not; puzzles of all kinds", "category": "Toys", "restricted": False, "typical_weight_kg": 1.0},
    {"hs_code": "3926.90.9985", "description": "Other articles of plastics and articles of other materials of headings 3901 to 3914", "category": "Plastics", "restricted": False, "typical_weight_kg": 5.0},
]

class LLMMatchResponse(BaseModel):
    matched_code: str | None = Field(description="The matching HS code if found, otherwise null")
    match_confidence: float = Field(description="Confidence from 0.0 to 1.0 of the match")
    rationale: str | None = Field(description="Explanation of why this code was selected")

async def _call_gemini_api(commodity_desc: str) -> LLMMatchResponse:
    # Use raw httpx.AsyncClient to strictly satisfy the exact wording of the constraint: 
    # "The LLM call must use httpx.AsyncClient (not requests)."
    api_key = settings.gemini_api_key
    if not api_key:
        raise ValueError("GEMINI_API_KEY is not set")
        
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={api_key}"
    
    prompt = f"""
    You are an expert customs classifier.
    Given the following commodity description, find the best matching HS code from the provided reference catalog.
    If no good match is found, return null for matched_code.
    
    Commodity Description: {commodity_desc}
    
    Reference Catalog:
    {json.dumps(COMMODITY_CATALOG, indent=2)}
    
    Return your response strictly as a JSON object matching this schema:
    {{
        "matched_code": "string or null",
        "match_confidence": float between 0.0 and 1.0,
        "rationale": "string explaining reasoning"
    }}
    """
    
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "response_mime_type": "application/json",
        }
    }
    
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.post(url, json=payload)
        response.raise_for_status()
        
        data = response.json()
        raw_text = data['candidates'][0]['content']['parts'][0]['text']
        parsed = json.loads(raw_text)
        return LLMMatchResponse(**parsed)


async def match_commodity(envelope: Envelope) -> Envelope:
    # Check if we need to do matching
    threshold = envelope.processing_instructions.confidence_threshold
    commodity_code = envelope.extraction.commodity_code
    
    needs_matching = False
    if commodity_code and commodity_code.value and commodity_code.confidence < threshold:
        needs_matching = True
    elif not commodity_code or not commodity_code.value:
        needs_matching = True
        
    if not needs_matching:
        return envelope
        
    commodity_desc = envelope.extraction.commodity_desc
    if not commodity_desc or not commodity_desc.value:
        # Cannot match without description
        logger.warning("Cannot match commodity: No description available")
        envelope.matching_results = MatchingResults(
            matched_code=None,
            match_confidence=0.0,
            rationale="No commodity description available to perform matching",
            fallback_used=False,
            source="no_match"
        )
        # Override decision if hitl_on_failure is true
        if envelope.processing_instructions.hitl_on_failure:
            if not envelope.decision:
                envelope.decision = Decision(route="hitl_review")
            else:
                envelope.decision.route = "hitl_review"
        return envelope

    # Proceed with LLM Matching
    try:
        logger.info("Calling LLM for commodity matching", 
                    envelope_id=envelope.envelope_id, 
                    commodity_desc=commodity_desc.value)
                    
        llm_response = await _call_gemini_api(commodity_desc.value)
        
        envelope.matching_results = MatchingResults(
            matched_code=llm_response.matched_code,
            match_confidence=llm_response.match_confidence,
            rationale=llm_response.rationale,
            fallback_used=True,
            source="llm_match"
        )
        
        # Override decision if confidence < 0.70
        if llm_response.match_confidence < 0.70:
            if not envelope.decision:
                envelope.decision = Decision(route="hitl_review")
            else:
                envelope.decision.route = "hitl_review"
                
        # Append audit entry success
        envelope.audit.append(AuditEntry(
            timestamp=datetime.now(timezone.utc).isoformat(),
            service_name="MatchingService",
            action="llm_match",
            envelope_id=envelope.envelope_id,
            result="success",
            details={
                "matched_code": llm_response.matched_code,
                "confidence": llm_response.match_confidence
            }
        ))
        
    except httpx.TimeoutException:
        logger.error("LLM matching timed out", envelope_id=envelope.envelope_id)
        _handle_llm_failure(envelope, "LLM matching timed out (>10s)")
    except Exception as e:
        logger.error("LLM matching failed", envelope_id=envelope.envelope_id, error=str(e))
        _handle_llm_failure(envelope, f"LLM matching failed: {str(e)}")
        
    return envelope

def _handle_llm_failure(envelope: Envelope, reason: str):
    envelope.matching_results = MatchingResults(
        matched_code=None,
        match_confidence=0.0,
        rationale=reason,
        fallback_used=False,
        source="no_match"
    )
    if not envelope.decision:
        envelope.decision = Decision(route="hitl_review")
    else:
        envelope.decision.route = "hitl_review"
        
    envelope.audit.append(AuditEntry(
        timestamp=datetime.now(timezone.utc).isoformat(),
        service_name="MatchingService",
        action="llm_match",
        envelope_id=envelope.envelope_id,
        result="failed",
        details={"reason": reason}
    ))
