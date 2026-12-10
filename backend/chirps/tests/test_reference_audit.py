from reference_audit import audit_reference_catalogues


def test_reference_catalogues_pass_structural_audit_without_operational_promotion():
    result = audit_reference_catalogues()
    assert result["status"] == "PASS_STRUCTURAL_AUDIT", result["errors"]
    assert result["crop_count"] > 0
    assert result["crop_source_count"] > 0
    assert result["operational_use_allowed"] is False
    assert result["errors"] == []
    assert "does not verify" in result["scope_note"]
