from pydantic import BaseModel, Field
from typing import Optional, List, Any, Literal
from datetime import datetime

class Tenant(BaseModel):
    id: str
    name: str

class DocumentInfo(BaseModel):
    type: str
    filename: str
    page_count: int

class ExtractedField(BaseModel):
    value: str
    confidence: float

class Extraction(BaseModel):
    shipment_id: Optional[ExtractedField] = None
    ship_date: Optional[ExtractedField] = None
    recipient_name: Optional[ExtractedField] = None
    commodity_code: Optional[ExtractedField] = None
    commodity_desc: Optional[ExtractedField] = None

class ProcessingInstructions(BaseModel):
    workflow: str
    confidence_threshold: float
    hitl_on_failure: bool

class ValidationFailedField(BaseModel):
    field: str
    reason: str

class ValidationResults(BaseModel):
    is_valid: bool
    failed_fields: List[ValidationFailedField] = []

class MatchingResults(BaseModel):
    matched_code: Optional[str] = None
    match_confidence: float
    rationale: Optional[str] = None
    fallback_used: bool
    source: Literal["catalog_exact", "llm_match", "no_match"]

class Decision(BaseModel):
    route: Literal["auto_approve", "hitl_review", "rejected"]

class AuditEntry(BaseModel):
    timestamp: str
    service_name: str
    action: str
    envelope_id: str
    result: str
    details: Any = None

class Envelope(BaseModel):
    envelope_id: str
    schema_version: str
    tenant: Tenant
    document: DocumentInfo
    extraction: Extraction
    processing_instructions: ProcessingInstructions
    
    validation_results: Optional[ValidationResults] = None
    matching_results: Optional[MatchingResults] = None
    decision: Optional[Decision] = None
    audit: List[AuditEntry] = []
