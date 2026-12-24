"""Security Regression Test Suite for CyberSquad SentinelMail.
Verifies fixes for:
1. Zero hardcoded secrets in backend source files.
2. Cypher query injection hardening and parameterization.
3. Server-Side Request Forgery (SSRF) defense on all internal/cloud metadata targets.
4. Safe degraded mode for unconfigured external services (Neo4j, Supabase).
"""
import os
import sys
from pathlib import Path

# Add backend directory to path
backend_dir = Path(__file__).resolve().parent
sys.path.insert(0, str(backend_dir))

from app.core.neo4j_engine import generate_cypher_statements, sync_to_neo4j_instance, CYPHER_INGEST_QUERY
from app.core.supabase_engine import sync_to_supabase, get_supabase_config
from app.core.web_sandbox_engine import is_safe_public_destination, inspect_url_dom_and_headers


def test_no_hardcoded_secrets():
    """Verify that sensitive passwords and service role keys are NOT hardcoded in code."""
    import re
    jwt_pattern = re.compile(r"eyJhbGciOi[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")
    
    py_files = list(backend_dir.glob("**/*.py"))
    for file_path in py_files:
        if file_path.name == "security_test.py":
            continue
        content = file_path.read_text(encoding="utf-8", errors="ignore")
        assert not jwt_pattern.search(content), f"Hardcoded JWT/Supabase secret detected in {file_path.name}!"
        assert "yVTQio3YhFR" not in content, f"Hardcoded password detected in {file_path.name}!"
    print("✓ Passed: Zero hardcoded secrets in backend source files.")


def test_cypher_injection_prevention():
    """Verify that malicious inputs cannot break out of Cypher string literals."""
    injection_sender = "attacker' OR 1=1 WITH n MATCH (m) DETACH DELETE m //"
    injection_target = "victim' OR '1'='1"
    injection_url = "http://phish.example.test/payload' OR 'a'='a"

    case_data = {
        "parsed": {
            "meta": {
                "from": injection_sender,
                "to": injection_target,
            }
        },
        "relay_info": {
            "origin_node": {
                "ip": "203.0.113.5",
                "geo": {"country": "India", "city": "Delhi", "asn": "AS133618"}
            }
        },
        "category_analysis": {"category_label": "Phishing / BEC"},
        "graph_topology": {"campaign_id": "CAMP' UNION ALL MATCH (x) RETURN x //"},
        "evidence": {"sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"},
        "threat": {"risk_score": 95},
        "aitm_analysis": [{"url": injection_url, "display_domain": "phish.example.test"}]
    }

    bundle = generate_cypher_statements(case_data)
    
    # 1. Parameterized template verification
    assert "$sender" in bundle["query_template"]
    assert "$recipient" in bundle["query_template"]
    assert "$campaign_id" in bundle["query_template"]
    assert bundle["parameters"]["sender"] == injection_sender
    assert bundle["parameters"]["recipient"] == injection_target

    # 2. Escaped query display verification: raw unescaped single quote followed by OR must not exist
    display_query = bundle["cypher_query"]
    assert "attacker' OR" not in display_query
    assert "attacker\\' OR" in display_query

    # 3. Graceful execution without credentials
    sync_result = sync_to_neo4j_instance(case_data)
    assert sync_result["neo4j_status"] in ("CONFIG_PENDING", "LIVE_SYNCED_TO_NEO4J_AURA")
    print("✓ Passed: Cypher query is properly parameterized and immune to string breakout.")


def test_ssrf_protection():
    """Verify that private, loopback, link-local, and cloud metadata targets are strictly blocked."""
    prohibited_urls = [
        "http://127.0.0.1:8000/internal-api",
        "http://127.0.0.2:80/",
        "http://localhost:3000/",
        "http://169.254.169.254/latest/meta-data/",
        "http://instance-data/latest/meta-data/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://10.0.0.1/admin",
        "http://172.16.0.1/dashboard",
        "http://172.31.255.255/secret",
        "http://192.168.1.1/router",
        "http://192.168.0.254/config",
        "file:///etc/passwd",
        "gopher://127.0.0.1:6379/_INFO",
    ]

    for url in prohibited_urls:
        is_safe, reason, resolved_ip = is_safe_public_destination(url)
        assert not is_safe, f"SSRF test failed! URL should have been blocked: {url}"
        
        # Test full inspect detonation flow
        detonation = inspect_url_dom_and_headers(url)
        assert detonation["status"] == "BLOCKED_SSRF_PROHIBITED", f"Status should be BLOCKED_SSRF_PROHIBITED for {url}"
        assert detonation["http_status"] == 403, f"HTTP status should be 403 for {url}"
        assert detonation["risk_score"] == 100.0, f"Risk score should be 100.0 for {url}"
        assert "SSRF Blocked" in detonation["threat_verdict"]

    # Verify a legitimate public destination passes IP validation (using literal public IP for offline sandbox)
    is_safe_pub, reason_pub, ip_pub = is_safe_public_destination("https://93.184.216.34")
    assert is_safe_pub, f"Legitimate public URL should pass validation: {reason_pub}"
    assert ip_pub == "93.184.216.34"

    # Verify IPv4-mapped IPv6 loopback is also blocked
    is_safe_v6, _, _ = is_safe_public_destination("http://[::ffff:127.0.0.1]/")
    assert not is_safe_v6, "IPv4-mapped IPv6 loopback must be blocked!"
    print(f"✓ Passed: SSRF protection blocked {len(prohibited_urls)} prohibited targets, validated public target.")


def test_cyberlab_ssrf_and_wordlist_allowlist():
    """Verify CyberLab SSRF guards (url_lab, recon headers, web_analyze) and wordlist allowlist."""
    from app.core import cyberlab_engine

    for bad_url in (
        "http://127.0.0.1:8000/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::ffff:127.0.0.1]/",
        "http://localhost/admin",
    ):
        res_url = cyberlab_engine.url_lab(bad_url)
        assert res_url.get("blocked") is True, f"url_lab should block {bad_url}"

        res_recon = cyberlab_engine.recon(bad_url, "headers")
        assert "error" in res_recon, f"recon headers should block {bad_url}"

        res_web = cyberlab_engine.web_analyze(bad_url)
        assert "error" in res_web, f"web_analyze should block {bad_url}"

    # Wordlist path outside allowlist must be rejected
    wl_res = cyberlab_engine.hash_crack("5f4dcc3b5aa765d61d8327deb882cf99", "/etc/passwd")
    assert "error" in wl_res and "allowed" in wl_res["error"]
    print("✓ Passed: CyberLab SSRF guards and wordlist allowlist enforced.")


def test_sandbox_auth_and_xss_hardening():
    """Verify FastAPI sandbox endpoints fail closed without token and web_sandbox_engine avoids innerHTML XSS."""
    from fastapi.testclient import TestClient
    from app.main import app
    from app.core.web_sandbox_engine import inspect_url_dom_and_headers

    client = TestClient(app)
    orig_token = os.environ.get("SANDBOX_AUTH_TOKEN")
    try:
        os.environ.pop("SANDBOX_AUTH_TOKEN", None)
        r_unconf = client.get("/api/v1/sandbox/lab/toolbox")
        assert r_unconf.status_code == 503, f"Expected 503 when token unset, got {r_unconf.status_code}"

        os.environ["SANDBOX_AUTH_TOKEN"] = "test-sandbox-secret-token-12345"
        r_noauth = client.post("/api/v1/sandbox/app/labshell")
        assert r_noauth.status_code == 401

        r_ok = client.get(
            "/api/v1/sandbox/lab/toolbox",
            headers={"Authorization": "Bearer test-sandbox-secret-token-12345"},
        )
        assert r_ok.status_code == 200

        r_bad_b64 = client.post(
            "/api/v1/sandbox/lab/auto-triage",
            headers={"Authorization": "Bearer test-sandbox-secret-token-12345"},
            json={"eml_b64": "!!!not-valid-base64!!!"},
        )
        assert r_bad_b64.status_code == 400
    finally:
        if orig_token is None:
            os.environ.pop("SANDBOX_AUTH_TOKEN", None)
        else:
            os.environ["SANDBOX_AUTH_TOKEN"] = orig_token

    # Verify web_sandbox_engine no longer uses toast.innerHTML or wildcard postMessage
    engine_src = (backend_dir / "app" / "core" / "web_sandbox_engine.py").read_text(encoding="utf-8")
    assert "toast.innerHTML" not in engine_src
    assert "postMessage(" in engine_src and ", '*')" not in engine_src
    print("✓ Passed: Sandbox auth fail-closed, base64 validation, and DOM XSS hardening.")


def test_supabase_graceful_handling():
    """Verify Supabase engine handles missing environment credentials gracefully without crashing."""
    config = get_supabase_config()
    assert "has_credentials" in config
    assert "url" in config

    dummy_case = {
        "case_id": "TEST-CASE-01",
        "evidence": {"sha256": "abcdef1234567890"},
        "threat": {"risk_score": 10, "status": "LOW"},
    }
    result = sync_to_supabase(dummy_case)
    assert result["status"] in ("LOCAL_VAULT_ACTIVE", "CONFIG_PENDING", "LIVE_SYNCED_TO_SUPABASE", "TABLE_CREATION_REQUIRED")
    print("✓ Passed: Supabase engine safely handles configuration state.")


if __name__ == "__main__":
    test_no_hardcoded_secrets()
    test_cypher_injection_prevention()
    test_ssrf_protection()
    test_cyberlab_ssrf_and_wordlist_allowlist()
    test_sandbox_auth_and_xss_hardening()
    test_supabase_graceful_handling()
    print("\n🎉 ALL CRITICAL SECURITY & VULNERABILITY TESTS PASSED SUCCESSFULLY!")
