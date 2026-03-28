import pytest
import httpx
from fastapi.testclient import TestClient
from app.main import app
from app.services.matching import LLMMatchResponse
from unittest.mock import patch, AsyncMock

client = TestClient(app)

def create_valid_envelope():
    return {
        "envelope_id": "test_env_1",
        "schema_version": "envelope-v1",
        "tenant": {"id": "test_tenant", "name": "Test Inc."},
        "document": {"type": "shipping_manifest", "filename": "test.pdf", "page_count": 1},
        "extraction": {
            "shipment_id": {"value": "SHP-123", "confidence": 0.95},
            "ship_date": {"value": "2026-03-20", "confidence": 0.90},
            "recipient_name": {"value": "Test Recipient", "confidence": 0.85},
            "commodity_code": {"value": "8471.30.0100", "confidence": 0.85},
            "commodity_desc": {"value": "Portable computer", "confidence": 0.95}
        },
        "processing_instructions": {
            "workflow": "manifest-v1",
            "confidence_threshold": 0.80,
            "hitl_on_failure": True
        },
        "validation_results": None,
        "matching_results": None,
        "decision": None,
        "audit": []
    }

def test_health_check():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"

def test_happy_path_auto_approve():
    envelope = create_valid_envelope()
    response = client.post("/process", json=envelope)
    
    assert response.status_code == 200
    res_data = response.json()
    assert res_data["validation_results"]["is_valid"] is True
    assert res_data["decision"]["route"] == "auto_approve"
    assert res_data["matching_results"] is None

def test_low_confidence_recipient_hitl_review():
    envelope = create_valid_envelope()
    envelope["extraction"]["recipient_name"]["confidence"] = 0.50 # Below 0.80 threshold
    
    response = client.post("/process", json=envelope)
    
    assert response.status_code == 200
    res_data = response.json()
    assert res_data["validation_results"]["is_valid"] is False
    assert res_data["decision"]["route"] == "hitl_review"
    assert any(f["field"] == "recipient_name" for f in res_data["validation_results"]["failed_fields"])

@patch("app.services.matching._call_gemini_api", new_callable=AsyncMock)
def test_low_confidence_commodity_code_triggers_llm(mock_llm):
    mock_llm.return_value = LLMMatchResponse(
        matched_code="8471.30.0100", 
        match_confidence=0.95, 
        rationale="Mock rationale"
    )
    
    envelope = create_valid_envelope()
    envelope["extraction"]["commodity_code"]["confidence"] = 0.60 # Trigger matching
    
    response = client.post("/process", json=envelope)
    
    assert response.status_code == 200
    res_data = response.json()
    
    mock_llm.assert_called_once()
    assert res_data["matching_results"]["matched_code"] == "8471.30.0100"
    assert res_data["matching_results"]["source"] == "llm_match"
    # Even though matching succeeded and had high confidence, validation failed earlier
    # wait, validation failed due to low confidence on commodity_code, so route should be hitl_review
    assert res_data["decision"]["route"] == "hitl_review"
    assert res_data["matching_results"]["match_confidence"] == 0.95

def test_invalid_envelope_returns_422():
    envelope = create_valid_envelope()
    # Remove required field shipment_id
    del envelope["extraction"]["shipment_id"]
    
    response = client.post("/process", json=envelope)
    assert response.status_code == 422
    assert "message" in response.json()["detail"]
    assert "extraction.shipment_id" in response.json()["detail"]["failed_fields"]

@patch("app.services.matching._call_gemini_api", new_callable=AsyncMock)
def test_llm_failure_graceful_degradation(mock_llm):
    mock_llm.side_effect = httpx.TimeoutException("Timeout")
    
    envelope = create_valid_envelope()
    envelope["extraction"]["commodity_code"]["confidence"] = 0.60 # Trigger matching
    
    response = client.post("/process", json=envelope)
    
    assert response.status_code == 200
    res_data = response.json()
    
    assert res_data["matching_results"]["source"] == "no_match"
    assert res_data["matching_results"]["fallback_used"] is False
    assert res_data["decision"]["route"] == "hitl_review"
    
    audit_events = [a["action"] for a in res_data["audit"]]
    assert "llm_match" in audit_events
    for audit in res_data["audit"]:
        if audit["action"] == "llm_match":
            assert audit["result"] == "failed"
            assert "Timeout" in audit["details"]["reason"]
