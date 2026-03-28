from datetime import datetime, timezone, timedelta
from fastapi import HTTPException
from app.models import Envelope, ValidationResults, ValidationFailedField, Decision, AuditEntry
from structlog import get_logger

logger = get_logger()

def validate_envelope(envelope: Envelope) -> Envelope:
    """Validates the envelope and returns the enriched envelope."""
    
    failed_schema = []
    
    # Schema check
    if not envelope.extraction.shipment_id or not envelope.extraction.shipment_id.value:
        failed_schema.append("extraction.shipment_id")
    if not envelope.extraction.recipient_name or not envelope.extraction.recipient_name.value:
        failed_schema.append("extraction.recipient_name")
        
    has_commodity_code = envelope.extraction.commodity_code and envelope.extraction.commodity_code.value
    has_commodity_desc = envelope.extraction.commodity_desc and envelope.extraction.commodity_desc.value
    
    if not has_commodity_code and not has_commodity_desc:
        failed_schema.append("extraction.commodity_code or extraction.commodity_desc")
        
    if failed_schema:
        # Schema fails should raise 422
        logger.warning("Envelope failed schema validation", failed_fields=failed_schema)
        raise HTTPException(
            status_code=422,
            detail={"message": "Missing required fields", "failed_fields": failed_schema}
        )
        
    failed_fields = []
    threshold = envelope.processing_instructions.confidence_threshold
    
    # Confidence checks
    fields_to_check = {
        "shipment_id": envelope.extraction.shipment_id,
        "ship_date": envelope.extraction.ship_date,
        "recipient_name": envelope.extraction.recipient_name,
        "commodity_code": envelope.extraction.commodity_code,
        "commodity_desc": envelope.extraction.commodity_desc,
    }
    
    for field_name, ext_field in fields_to_check.items():
        if ext_field and ext_field.confidence < threshold:
            failed_fields.append(ValidationFailedField(
                field=field_name,
                reason=f"Confidence {ext_field.confidence} below threshold {threshold}"
            ))
            
    # Date validation
    if envelope.extraction.ship_date and envelope.extraction.ship_date.value:
        date_str = envelope.extraction.ship_date.value
        try:
            ship_date = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            now = datetime.now(timezone.utc)
            
            if ship_date > now:
                failed_fields.append(ValidationFailedField(
                    field="ship_date",
                    reason="Ship date cannot be in the future"
                ))
            elif ship_date < now - timedelta(days=365):
                failed_fields.append(ValidationFailedField(
                    field="ship_date",
                    reason="Ship date cannot be older than 365 days"
                ))
        except ValueError:
            failed_fields.append(ValidationFailedField(
                field="ship_date",
                reason="Invalid date format, expected YYYY-MM-DD"
            ))

    # Decision routing
    is_valid = len(failed_fields) == 0
    route = "auto_approve"
    if not is_valid:
        if envelope.processing_instructions.hitl_on_failure:
            route = "hitl_review"
        else:
            route = "rejected"
            
    envelope.validation_results = ValidationResults(
        is_valid=is_valid,
        failed_fields=failed_fields,
    )
    envelope.decision = Decision(route=route)
    
    # Audit entry
    envelope.audit.append(AuditEntry(
        timestamp=datetime.now(timezone.utc).isoformat(),
        service_name="ValidationService",
        action="validate",
        envelope_id=envelope.envelope_id,
        result="success" if is_valid else "failed",
        details={"failed_fields": [f.model_dump() for f in failed_fields]} if failed_fields else None
    ))
    
    return envelope
