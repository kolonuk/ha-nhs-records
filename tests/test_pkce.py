from custom_components.nhs_records.nhs_client import challenge_for

# Test vector from RFC 7636, Appendix B.
def test_challenge_matches_rfc7636_vector():
    assert challenge_for("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk") == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
