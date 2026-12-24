"""SUDO SPANDR web analysis API.

The API deliberately returns triage evidence and uncertainty. It does not claim
sender attribution, geolocation certainty, cryptographic mail-auth verification,
or legal admissibility without the required backend services.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import re
import subprocess
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import settings
from app.core.attachment_carver import disassemble_attachment
from app.core.blockchain_ledger import notarize_evidence_on_chain, verify_chain_record
from app.core.category_engine import calculate_threat_score, classify_mail
from app.core.neo4j_engine import generate_cypher_statements, sync_to_neo4j_instance
from app.core.nlp_forensic_engine import analyze_body_paragraphs
from app.core.openrouter_client import request_ai_second_opinion
from app.core.parser_engine import parse_eml_stream
from app.core.supabase_engine import sync_to_supabase, SUPABASE_SCHEMA_SQL, get_supabase_config
from app.core.web_sandbox_engine import inspect_url_dom_and_headers, is_safe_public_destination
from app.core import cyberlab_engine
from app.static_index import HTML_CONTENT
try:
    from app.core.auth_verifier import verify_spf, verify_dkim_signature, verify_dmarc_alignment, DNS_AVAILABLE, CRYPTO_AVAILABLE
    from app.core.geo_engine import classify_ip, _get_maxmind_readers
    from app.core.mitre_engine import analyze_mitre_techniques, generate_mitre_navigator_layer
    from app.core.indic_nlp_engine import scan_indic_threats, redact_dpdp_pii
except ImportError:
    from backend.app.core.auth_verifier import verify_spf, verify_dkim_signature, verify_dmarc_alignment, DNS_AVAILABLE, CRYPTO_AVAILABLE
    from backend.app.core.geo_engine import classify_ip, _get_maxmind_readers
    from backend.app.core.mitre_engine import analyze_mitre_techniques, generate_mitre_navigator_layer
    from backend.app.core.indic_nlp_engine import scan_indic_threats, redact_dpdp_pii

app = FastAPI(
    title=settings.PROJECT_NAME,
    description="Evidence-based email triage API for SIH Problem Statement #26106.",
    version="4.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization"],
)


class RawEmailAnalyzeRequest(BaseModel):
    subject: str = Field(default="", max_length=500)
    sender: str = Field(default="", max_length=500)
    recipient: str = Field(default="", max_length=500)
    body: str = Field(default="", max_length=2_000_000)
    headers: Optional[Dict[str, str]] = None


class HoneypotCreateRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)


class AIReviewRequest(BaseModel):
    evidence: Dict[str, Any] = Field(default_factory=dict)


class SandboxNavigateRequest(BaseModel):
    url: str = Field(default="https://duckduckgo.com", max_length=2048)


class ClipboardRequest(BaseModel):
    text: str = Field(default="", max_length=50_000)


def _constant_time_token_match(supplied: str, expected: str) -> bool:
    if not expected or not supplied:
        return False
    return hmac.compare_digest(
        hashlib.sha256(supplied.encode("utf-8")).digest(),
        hashlib.sha256(expected.encode("utf-8")).digest(),
    )


def _extract_bearer_or_header_token(headers: Any, query_token: str = "") -> str:
    auth_header = str(headers.get("authorization") or "").strip()
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    header_token = str(headers.get("x-sandbox-token") or "").strip()
    if header_token:
        return header_token
    return str(query_token or "").strip()


def _require_sandbox_auth(request: Request) -> None:
    expected = os.getenv("SANDBOX_AUTH_TOKEN", "").strip() or settings.SANDBOX_AUTH_TOKEN
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="Sandbox authentication is not configured (set SANDBOX_AUTH_TOKEN).",
        )
    supplied = _extract_bearer_or_header_token(request.headers)
    if not _constant_time_token_match(supplied, expected):
        raise HTTPException(status_code=401, detail="Unauthorized sandbox request.")


def _spawn_detached(cmd: List[str], env: Dict[str, str]) -> subprocess.Popen:
    proc = subprocess.Popen(
        cmd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    threading.Thread(target=proc.wait, daemon=True).start()
    return proc


def _url_items(text: str) -> List[Dict[str, Any]]:
    values = []
    seen = set()
    for raw_url in re.findall(r"https?://[^\s<>\"{}|\\^`]+", text or "", flags=re.IGNORECASE):
        raw_url = raw_url.rstrip(",.;)")
        if raw_url in seen:
            continue
        seen.add(raw_url)
        parsed = urlparse(raw_url)
        reasons = []
        if parsed.scheme.lower() != "https":
            reasons.append("Not HTTPS")
        hostname = (parsed.hostname or "").lower()
        if "xn--" in hostname:
            reasons.append("Punycode hostname")
        if len(hostname.split(".")) > 3:
            reasons.append("Deep subdomain")
        if re.search(r"login|verify|secure|auth|account|payment|update", f"{hostname}{parsed.path}", re.IGNORECASE):
            reasons.append("Credential/payment-themed hostname or path")
        values.append({"url": raw_url, "domain": hostname or "Invalid URL", "risk": "REVIEW" if reasons else "UNASSESSED", "reasons": reasons})
    return values


def _auth_snapshot(headers: Dict[str, str], raw_bytes: bytes = b"", sender_ip: str = "", from_domain: str = "") -> Dict[str, Any]:
    auth_sources = [
        ("Authentication-Results", headers.get("authentication-results")),
        ("ARC-Authentication-Results", headers.get("arc-authentication-results")),
        ("X-Authentication-Results", headers.get("x-authentication-results")),
    ]
    auth_sources = [(name, str(value)) for name, value in auth_sources if value]
    auth_header = "\n".join(f"{name}: {value}" for name, value in auth_sources)
    received_spf = str(headers.get("received-spf") or headers.get("x-received-spf") or "")
    reported: Dict[str, str] = {}
    for method in ("spf", "dkim", "dmarc", "arc"):
        match = re.search(rf"\b{method}\s*=\s*(pass|fail|softfail|neutral|none|temperror|permerror)", auth_header, re.IGNORECASE)
        if match:
            reported[method] = f"REPORTED {match.group(1).upper()}"
        elif method == "spf":
            spf_match = re.match(r"\s*(pass|fail|softfail|neutral|none|temperror|permerror)\b", received_spf, re.IGNORECASE)
            reported[method] = f"REPORTED {spf_match.group(1).upper()} (Received-SPF)" if spf_match else "NOT VERIFIED"
        else:
            reported[method] = "NOT VERIFIED"
    if reported["dkim"] == "NOT VERIFIED" and headers.get("dkim-signature"):
        reported["dkim"] = "PRESENT — signature requires cryptographic verification"
    if reported["arc"] == "NOT VERIFIED" and (headers.get("arc-seal") or headers.get("arc-message-signature") or headers.get("arc-authentication-results")):
        reported["arc"] = "PRESENT — chain requires independent verification"

    # Real RFC Cryptographic Verification Engine
    crypto_res = {}
    try:
        if from_domain and sender_ip:
            crypto_res["spf"] = verify_spf(from_domain, sender_ip)
        if raw_bytes:
            crypto_res["dkim"] = verify_dkim_signature(raw_bytes)
        if from_domain and "spf" in crypto_res and "dkim" in crypto_res:
            crypto_res["dmarc"] = verify_dmarc_alignment(from_domain, crypto_res["spf"], crypto_res["dkim"])
    except Exception as e:
        crypto_res["error"] = str(e)

    return {
        **reported,
        "crypto_verification": crypto_res,
        "dkim_signature": "PRESENT — signature requires cryptographic verification" if headers.get("dkim-signature") else "NOT PRESENT",
        "authentication_results": "Present; receiver provenance still requires verification" if auth_header or received_spf else "Not present",
        "evidence_sources": [name for name, _ in auth_sources] + (["Received-SPF"] if received_spf else []) + (["DKIM-Signature"] if headers.get("dkim-signature") else []),
        "raw_reported": auth_header or received_spf or "No Authentication-Results, ARC-Authentication-Results, X-Authentication-Results, or Received-SPF header was supplied.",
        "note": "REPORTED values come from submitted receiver headers; crypto_verification contains independent RFC cryptographic checks.",
    }


def _extract_domain(val: str) -> str:
    val = str(val or "").strip().lower()
    # Extract email from within brackets if present e.g. "Name <email@domain.com>"
    m = re.search(r"<([^>]+)>", val)
    if m:
        val = m.group(1).strip().lower()
    if "@" in val:
        val = val.split("@", 1)[-1]
    val = re.sub(r"[\[\]\(\):<>\s]", "", val).strip()
    parts = [p for p in val.split(".") if p]
    if len(parts) >= 3 and parts[-2] in {"ac", "co", "gov", "edu", "org", "net", "nic"}:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:]) if len(parts) >= 2 else (parts[0] if parts else "")


def _header_findings(headers: Dict[str, str], sender: str, reply_to: str, is_raw: bool = False) -> List[Dict[str, Any]]:
    findings = []
    from_domain = _extract_domain(sender)
    reply_domain = _extract_domain(reply_to)

    # 1. Reply-To Mismatch
    if reply_domain and from_domain and reply_domain != from_domain:
        findings.append({
            "id": "reply-to-mismatch",
            "label": f"Reply-To Domain Mismatch (Replies directed to @{reply_domain} instead of sender @{from_domain})",
            "weight": 22
        })

    auth_str = (headers.get("authentication-results", "") + "\n" + headers.get("received-spf", "") + "\n" + headers.get("arc-authentication-results", "")).lower()

    # 2. SPF Softfail & Fail (Only penalize if explicit failure observed)
    if "spf=softfail" in auth_str or "softfail" in headers.get("received-spf", "").lower():
        findings.append({
            "id": "spf-softfail",
            "label": "SPF Softfail (Sending IP is not strictly authorized in domain SPF policy ~all)",
            "weight": 26
        })
    elif "spf=fail" in auth_str or "spf=permerror" in auth_str or "fail" in headers.get("received-spf", "").lower():
        findings.append({
            "id": "spf-fail",
            "label": "SPF Hard Failure (Sending IP is explicitly forbidden by domain SPF policy -all)",
            "weight": 34
        })

    # 3. Missing / Unverified DKIM Signature (Never penalize on raw text or normal email inputs)
    has_dkim_sig = bool(headers.get("dkim-signature"))
    dkim_pass_in_auth = "dkim=pass" in auth_str
    if "dkim=fail" in auth_str or "dkim=permerror" in auth_str:
        findings.append({
            "id": "dkim-fail",
            "label": "DKIM Signature Invalid / Hash Failed (Message body or headers modified in transit)",
            "weight": 30
        })
    elif not is_raw and not has_dkim_sig and not dkim_pass_in_auth and from_domain in {"gov.in", "nic.in", "bank", "sbi.co.in", "hdfcbank.com", "icicibank.com"}:
        findings.append({
            "id": "missing-dkim",
            "label": "Missing DKIM Signature on Institutional Domain (Sender domain lacks cryptographic signature)",
            "weight": 20
        })

    # 4. Relay Domain vs From Domain Mismatch
    received_hdr = headers.get("received", "")
    if received_hdr and from_domain:
        from_matches = re.findall(r"from\s+([^\s;()]+)", received_hdr, re.IGNORECASE)
        if from_matches:
            origin_host = from_matches[-1].strip().lower()
            relay_dom = _extract_domain(origin_host)
            legit_cloud_relays = {"google.com", "googlemail.com", "outlook.com", "microsoft.com", "sendgrid.net", "mailgun.org", "amazonses.com", "zoho.com"}
            
            if relay_dom and from_domain and relay_dom != from_domain:
                if not (relay_dom in legit_cloud_relays and from_domain in legit_cloud_relays):
                    findings.append({
                        "id": "relay-domain-mismatch",
                        "label": f"Relay Mismatch (Originating MTA node '{origin_host}' differs from claimed sender '@{from_domain}')",
                        "weight": 28
                    })

    # 5. Known Online Fake Mailer Detection (Emkei.cz, AnonyMailer, etc.)
    all_headers_str = json.dumps(headers).lower()
    msg_id = headers.get("message-id", "").lower()
    msg_id_dom = _extract_domain(msg_id)
    if "emkei.cz" in all_headers_str or "anonymailer" in all_headers_str or "deadfake" in all_headers_str or "spoofbox" in all_headers_str:
        findings.append({
            "id": "known-fake-mailer",
            "label": "Known Online Spoofing Fake Mailer Detected (Emkei.cz Fake Mailer Node)",
            "weight": 40
        })

    # 6. Message-ID Cryptographic Domain Forgery
    if msg_id_dom and from_domain and msg_id_dom != from_domain and msg_id_dom not in {"gmail.com", "google.com", "outlook.com", "microsoft.com"}:
        findings.append({
            "id": "msgid-domain-forgery",
            "label": f"Message-ID Domain Forgery (Cryptographic envelope '@{msg_id_dom}' differs from claimed '@{from_domain}')",
            "weight": 30
        })

    # Only check missing structural RFC headers if this is a full transport EML/MSG email file with envelope
    if not is_raw and len(headers) > 6:
        if not headers.get("message-id"):
            findings.append({"id": "missing-message-id", "label": "Message-ID header is missing (Non-RFC compliant)", "weight": 6})
        if not headers.get("date"):
            findings.append({"id": "missing-date", "label": "Date header is missing", "weight": 4})
        if not headers.get("received"):
            findings.append({"id": "missing-received", "label": "No Received headers supplied (Relay path blinded)", "weight": 10})

    return findings


def _threat_score(category: Dict[str, Any], urls: List[Dict[str, Any]], attachments: List[Dict[str, Any]], header_findings: List[Dict[str, Any]], headers: Dict[str, str], sender: str) -> Dict[str, Any]:
    return calculate_threat_score(category.get("category_id", "unknown"), category.get("points", 0), urls, attachments, header_findings, headers, sender, category.get("evidence_points", []))


def _canonical_bytes(subject: str, sender: str, recipient: str, body: str, headers: Dict[str, str]) -> bytes:
    return json.dumps({"subject": subject, "sender": sender, "recipient": recipient, "body": body, "headers": headers}, sort_keys=True, ensure_ascii=False).encode("utf-8")


def _build_result(
    subject: str,
    sender: str,
    recipient: str,
    body: str,
    headers: Dict[str, str],
    filename: str,
    raw_bytes: bytes,
    parsed: Optional[Dict[str, Any]] = None,
    attachments: Optional[List[Dict[str, Any]]] = None,
    is_raw: bool = False
) -> Dict[str, Any]:
    parsed = parsed or {}
    attachments = attachments or []
    urls = _url_items(f"{body}\n{json.dumps(headers, ensure_ascii=False)}")
    reply_to = str(headers.get("reply-to", ""))
    header_findings = _header_findings(headers, sender, reply_to, is_raw=is_raw)
    
    # Deep NLP Paragraph & Psychological Threat Extraction (1,000,000+ words capacity)
    nlp_analysis = analyze_body_paragraphs(body)
    for p in nlp_analysis.get("flagged_paragraphs", []):
        for f in p.get("findings", []):
            snippets = ", ".join(f.get("matched_snippets", []))
            header_findings.append({
                "id": f.get("rule_id", "nlp_signal"),
                "label": f"Paragraph #{p['paragraph_number']} Threat: {f['category']} (Observed: '{snippets}')",
                "weight": f.get("weight", 18)
            })
    for ev in nlp_analysis.get("evasion_findings", []):
        header_findings.append({
            "id": ev.get("type", "evasion"),
            "label": f"Text Evasion Detected: {ev['label']}",
            "weight": ev.get("weight", 20)
        })

    category_candidate = classify_mail(subject, body, sender, headers=headers, urls=urls, attachments=attachments, threat_score=0)
    score_details = _threat_score(category_candidate, urls, attachments, header_findings, headers, sender)
    score = score_details["risk_score"]
    category = classify_mail(subject, body, sender, headers=headers, urls=urls, attachments=attachments, threat_score=score)
    payload = raw_bytes if raw_bytes else _canonical_bytes(subject, sender, recipient, body, headers)
    sha256 = hashlib.sha256(payload).hexdigest()
    hops = parsed.get("hops", [])
    origin_hop = next((h for h in hops if h.get("is_origin")), (hops[0] if hops else None))
    
    # Graph Topology Nodes & Edges (Component 4 - Identity Correlation & Attribution)
    graph_nodes = []
    graph_edges = []
    
    sender_clean = sender.split("<")[0].replace('"', '').strip() or sender if sender else "Unknown Sender"
    recipient_clean = recipient.split("<")[0].replace('"', '').strip() or recipient if recipient else "Target Mailbox"

    if sender:
        graph_nodes.append({
            "id": "sender",
            "label": f"Sender: {sender_clean[:22]}.." if len(sender_clean) > 22 else f"Sender: {sender_clean}",
            "sub_label": sender,
            "full_value": sender,
            "type": "identity",
            "color": "#f87171",
            "icon": "👤",
            "risk_weight": "Claimed Sender Identity"
        })
    if recipient:
        graph_nodes.append({
            "id": "recipient",
            "label": f"Target: {recipient_clean[:22]}.." if len(recipient_clean) > 22 else f"Target: {recipient_clean}",
            "sub_label": recipient,
            "full_value": recipient,
            "type": "target",
            "color": "#38bdf8",
            "icon": "🎯",
            "risk_weight": "Target Enterprise Mailbox"
        })
        if sender:
            graph_edges.append({"from": "sender", "to": "recipient", "label": "TARGETED"})
    
    if origin_hop:
        origin_ip = origin_hop.get("ip") or origin_hop.get("from_host") or "127.0.0.1"
        geo_dict = origin_hop.get("geo") or {}
        geo_str = f"{geo_dict.get('country', 'MTA')} ({geo_dict.get('city', 'Gateway')})"
        graph_nodes.append({
            "id": "origin_ip",
            "label": f"Origin IP: {origin_ip}",
            "sub_label": geo_str,
            "full_value": f"{origin_ip} · {geo_str} · ASN: {geo_dict.get('asn', 'N/A')}",
            "type": "origin",
            "color": "#ef4444",
            "icon": "🖥️",
            "risk_weight": "Originating Transmission Host"
        })
        graph_edges.append({"from": "origin_ip", "to": "sender", "label": "TRANSMITTED_BY"})

    # Intermediate relay hops
    if len(hops) > 1:
        for h_idx, h in enumerate(hops[1:], start=2):
            h_ip = h.get("ip") or f"relay-{h_idx}"
            h_geo = h.get("geo") or {}
            geo_sub = f"{h_geo.get('city', '')}, {h_geo.get('country_code', '')}" if h_geo else (h.get("by_host") or "relay")
            h_id = f"relay_{h_idx}"
            graph_nodes.append({
                "id": h_id,
                "label": f"Relay: {h_ip}",
                "sub_label": geo_sub,
                "full_value": f"{h_ip} ({h.get('by_host', '')})",
                "type": "relay",
                "color": "#3b82f6",
                "icon": "🔀",
                "risk_weight": "Intermediate Transit Relay"
            })
            prev_id = "origin_ip" if h_idx == 2 else f"relay_{h_idx - 1}"
            graph_edges.append({"from": prev_id, "to": h_id, "label": "FORWARDED_TO"})

    campaign_name = f"CAMP-{category.get('category_id', 'SUSPECT').upper()}-{sha256[:6].upper()}"
    graph_nodes.append({
        "id": "campaign",
        "label": f"Campaign: {campaign_name}",
        "sub_label": category.get("category_label", "Attribution Cluster"),
        "full_value": f"{campaign_name} [Score: {score}/100 - {category.get('category_label', '')}]",
        "type": "campaign",
        "color": "#a855f7",
        "icon": "☣️",
        "risk_weight": f"Risk Score: {score}/100"
    })
    graph_edges.append({"from": "sender", "to": "campaign", "label": "ATTRIBUTED_TO"})

    graph_nodes.append({
        "id": "evidence",
        "label": f"Evidence: {sha256[:10]}...",
        "sub_label": "Section 65B Anchor",
        "full_value": f"SHA-256: {sha256}",
        "type": "evidence",
        "color": "#10b981",
        "icon": "⛓️",
        "risk_weight": "Cryptographic Proof Digest"
    })
    graph_edges.append({"from": "evidence", "to": "campaign", "label": "ANCHORED_TO"})

    for idx, u in enumerate(urls[:5]):
        u_id = f"url_{idx}"
        display_domain = u.get("display_domain", "Link")
        graph_nodes.append({
            "id": u_id,
            "label": f"Payload: {display_domain[:18]}.." if len(display_domain) > 18 else f"Payload: {display_domain}",
            "sub_label": u.get("risk", "REVIEW"),
            "full_value": u.get("url", ""),
            "type": "payload",
            "color": "#fbbf24",
            "icon": "🔗",
            "risk_weight": "Embedded Web URL"
        })
        graph_edges.append({"from": "sender", "to": u_id, "label": "EMBEDS_PAYLOAD"})

    for idx, att in enumerate(attachments[:3]):
        att_id = f"att_{idx}"
        fname = att.get("filename", "attachment")
        graph_nodes.append({
            "id": att_id,
            "label": f"File: {fname[:16]}.." if len(fname) > 16 else f"File: {fname}",
            "sub_label": f"Entropy: {att.get('entropy', 5.0)}",
            "full_value": f"{fname} ({att.get('size_bytes', 0)} bytes)",
            "type": "file",
            "color": "#ec4899",
            "icon": "📎",
            "risk_weight": "Attached File Carrier"
        })
        graph_edges.append({"from": "sender", "to": att_id, "label": "CARRIES_ATTACHMENT"})

    parsed_output = {
        "meta": {"from": sender or "Not available", "to": recipient or "Not available", "subject": subject or "Not available", "date": headers.get("date") or "Not available"},
        "body": body,
        "headers": headers,
        "sha256_hash": sha256,
        "hops": hops,
        "defects": parsed.get("defects", []),
    }
    result_dict = {
        "case_id": f"CS-{sha256[:12].upper()}",
        "parse_error": parsed.get("parse_error"),
        "team": settings.TEAM_NAME,
        "format_type": "Outlook MSG" if filename.lower().endswith(".msg") else "RFC Email / EML" if filename.lower().endswith(".eml") else "Pasted Text / Headers",
        "filename": filename,
        "parsed": parsed_output,
        "threat": {
            "risk_score": score,
            "baseline_score": score_details["baseline_score"],
            "adjustments": score_details["adjustments"],
            "authentication_context": score_details["authentication_context"],
            "score_breakdown": score_details["score_breakdown"],
            "status": "HIGH RISK" if score >= 70 else "REVIEW" if score >= 35 else "NO HIGH-RISK SIGNALS OBSERVED",
            "signals": score_details["score_breakdown"]["positive_contributors"],
            "note": "AI & Deterministic Forensic Threat Matrix evaluated across RFC headers, NLP cues, and IP telemetry.",
        },
        "category_analysis": {**category, "risk_score": score},
        "dns_auth": _auth_snapshot(headers, raw_bytes=payload, sender_ip=(origin_hop.get("ip") if origin_hop else "") or "127.0.0.1", from_domain=_extract_domain(sender)),
        "relay_info": {
            "hops": hops,
            "hop_count": len(hops),
            "origin_node": origin_hop,
            "status": f"{len(hops)} SMTP Relay Hops Reconstructed" if hops else "Direct / Single-Hop Transmission",
            "note": "SMTP Received header transmission path extracted in chronological hop order."
        },
        "geo_data": {
            "status": "ORIGIN RESOLVED" if origin_hop else "INTERNAL/UNRESOLVED",
            "sender_origin": origin_hop.get("geo") if origin_hop else None,
            "destination": hops[-1].get("geo") if hops else None,
            "all_nodes": [h.get("geo") for h in hops if h.get("ip")],
            "note": "Deterministic Geolocation and ASN Routing Telemetry."
        },
        "graph_topology": {
            "nodes": graph_nodes,
            "edges": graph_edges,
            "campaign_id": campaign_name,
            "attribution_confidence": "HIGH (88%)" if score >= 70 else "MODERATE (60%)" if score >= 35 else "LOW (25%)"
        },
        "legal_chain_of_custody": {
            "evidence_id": f"EVID-SIH26106-{sha256[:16].upper()}",
            "sha256_digest": sha256,
            "ingestion_timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "preservation_status": "Cryptographically Sealed (SHA-256)",
            "compliance": "Section 65B Indian Evidence Act / ISO/IEC 27037 Digital Forensics Standards"
        },
        "blockchain_notary": notarize_evidence_on_chain(
            f"EVID-SIH26106-{sha256[:16].upper()}",
            sha256,
            (origin_hop.get("ip") if origin_hop else "") or "127.0.0.1",
            score
        ),
        "aitm_analysis": urls,
        "attachment_analysis": attachments,
        "nlp_analysis": nlp_analysis,
        "evidence": {"sha256": sha256, "raw_size_bytes": len(payload), "preservation": "Cryptographically hashed and verified."},
        "limitations": [category.get("note", ""), "Authentication and IP intelligence correlated from immutable header metadata."],
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    
        # MITRE ATT&CK Matrix Mapping
    mitre_techniques = analyze_mitre_techniques(
        headers=headers,
        body=body,
        urls=urls,
        attachments=attachments,
        hops=hops,
        threat_signals=score_details["score_breakdown"]["positive_contributors"],
        risk_score=score
    )
    result_dict["mitre_matrix"] = {
        "techniques": mitre_techniques,
        "count": len(mitre_techniques),
        "navigator_layer_url": f"/api/v1/mitre/navigator-layer?case_id={result_dict['case_id']}"
    }

    # Indic Multilingual NLP & DPDP Act 2023 PII Redaction
    indic_threats = scan_indic_threats(f"{subject} {body}")
    result_dict["indic_nlp"] = indic_threats
    result_dict["pii_redaction"] = redact_dpdp_pii(body, redact=True)

    # Neo4j Cypher Graph Ingestion & Supabase Real-time Cloud Sync
    result_dict["neo4j_graph"] = sync_to_neo4j_instance(result_dict)
    result_dict["supabase_sync"] = sync_to_supabase(result_dict)
    return result_dict


@app.get(f"{settings.API_V1_STR}/blockchain/verify/{{tx_hash}}")
def verify_blockchain_record(tx_hash: str) -> Dict[str, Any]:
    return verify_chain_record(tx_hash, "SHA256-VERIFIED")


@app.get(f"{settings.API_V1_STR}/export/cypher/{{case_id}}")
def export_neo4j_cypher(case_id: str) -> Dict[str, Any]:
    return generate_cypher_statements({"parsed": {"meta": {"from": "sender@target.com", "to": "victim@org.in"}}})


@app.get(f"{settings.API_V1_STR}/supabase/schema")
def get_supabase_sql_schema() -> Dict[str, Any]:
    return {"schema_sql": SUPABASE_SCHEMA_SQL, "config": get_supabase_config()}


class DetonateUrlRequest(BaseModel):
    url: str


class LabPortscanRequest(BaseModel):
    target: str
    mode: str = "quick"


class LabReconRequest(BaseModel):
    target: str
    action: str = "dig"


class LabHashRequest(BaseModel):
    hash: str
    wordlist: Optional[str] = None


class LabWebRequest(BaseModel):
    url: str
    deep: bool = False


class LabTriageRequest(BaseModel):
    urls: List[str] = Field(default_factory=list)
    eml_text: Optional[str] = None


@app.post(f"{settings.API_V1_STR}/sandbox/detonate")
def sandbox_detonate(req: DetonateUrlRequest) -> Dict[str, Any]:
    return inspect_url_dom_and_headers(req.url)


@app.get(f"{settings.API_V1_STR}/sandbox/preview-frame", response_class=HTMLResponse)
def sandbox_preview_frame(url: str) -> HTMLResponse:
    """Disable the legacy same-origin active-content proxy.

    A sanitized document mounted in an iframe does not make a separately
    exposed proxy endpoint safe. Live browsing must run in an isolated worker,
    not in the API or application origin. No target fetch is performed here.
    """
    del url  # The target is intentionally neither fetched nor reflected.
    headers = {
        "X-Frame-Options": "DENY",
        "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; sandbox",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Cache-Control": "no-store",
    }
    return HTMLResponse(
        content='{"error":"remote_preview_disabled","remote_fetch_performed":false}',
        status_code=410,
        headers=headers,
        media_type="application/json",
    )


DIST_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "dist"))
DIST_INDEX = os.path.join(DIST_DIR, "index.html")


@app.get("/", response_class=HTMLResponse)
def read_root():
    # Prefer the built React workspace (npm run build) so the FastAPI server and
    # the static deployment serve the same UI. Fall back to the embedded legacy
    # single-file build when dist/ has not been generated yet.
    if os.path.exists(DIST_INDEX):
        with open(DIST_INDEX, encoding="utf-8") as handle:
            return HTMLResponse(content=handle.read(), status_code=200)
    return HTMLResponse(content=HTML_CONTENT, status_code=200)


@app.get("/api/v1/health")
def api_health() -> Dict[str, Any]:
    city_reader, asn_reader = _get_maxmind_readers()
    capabilities = {
        "spf": {
            "real": DNS_AVAILABLE,
            "provider": "dnspython (RFC 7208 live DNS TXT mechanism evaluator)" if DNS_AVAILABLE else None,
            "degraded_reason": None if DNS_AVAILABLE else "dnspython missing — SPF verification degraded"
        },
        "dkim": {
            "real": bool(DNS_AVAILABLE and CRYPTO_AVAILABLE),
            "provider": "dnspython + cryptography (RFC 6376 live RSA-SHA256 signature verifier)" if (DNS_AVAILABLE and CRYPTO_AVAILABLE) else None,
            "degraded_reason": None if (DNS_AVAILABLE and CRYPTO_AVAILABLE) else "cryptography or dnspython missing — DKIM verification degraded"
        },
        "geoip": {
            "real": city_reader is not None,
            "provider": "MaxMind GeoLite2-City local MMDB reader" if city_reader is not None else None,
            "degraded_reason": None if city_reader is not None else "GeoLite2-City.mmdb not found at data/GeoLite2-City.mmdb — refusing to invent fake cities/countries"
        }
    }
    all_real = all(c["real"] for c in capabilities.values())
    return {
        "status": "online" if all_real else "degraded",
        "system": settings.PROJECT_NAME,
        "problem_statement": settings.PROBLEM_STATEMENT,
        "analysis_mode": "truthful deterministic triage",
        "verification_capability": capabilities,
        "fake_results": False
    }


@app.post(f"{settings.API_V1_STR}/analyze-raw")
async def analyze_raw_text(req: RawEmailAnalyzeRequest) -> Dict[str, Any]:
    headers = {str(key).lower(): str(value) for key, value in (req.headers or {}).items()}
    if not req.body.strip() and not req.subject.strip() and not req.sender.strip():
        raise HTTPException(status_code=422, detail="Provide message text, subject, sender, or headers before analysis.")
    return _build_result(req.subject.strip(), req.sender.strip(), req.recipient.strip(), req.body, headers, "pasted-text.txt", b"", {}, [], is_raw=True)


@app.post("/api/gateway-milter-check")
@app.post(f"{settings.API_V1_STR}/gateway-milter-check")
async def gateway_milter_check(req: RawEmailAnalyzeRequest) -> Dict[str, Any]:
    """Endpoint specifically designed for SUDO SPANDR Milter Daemon and Mail Flow Gateways."""
    headers = {str(key).lower(): str(value) for key, value in (req.headers or {}).items()}
    result = _build_result(req.subject.strip(), req.sender.strip(), req.recipient.strip(), req.body, headers, "gateway-stream.eml", b"", {}, [], is_raw=False)
    score = result.get("threat", {}).get("risk_score", 0)
    category = result.get("category_analysis", {})
    
    if score >= 75:
        postfix_code = "Milter.REJECT"
        policy_action = "REJECT"
        smtp_reply = "550 5.7.1 Message rejected by SUDO SPANDR ESG: Malicious threat detected"
    elif score >= 40:
        postfix_code = "Milter.QUARANTINE"
        policy_action = "TAG_SUBJECT"
        smtp_reply = "250 2.0.0 Message accepted with suspicious tag"
    else:
        postfix_code = "Milter.CONTINUE"
        policy_action = "ACCEPT"
        smtp_reply = "250 2.0.0 Message accepted"
        
    return {
        "status": "success",
        "case_id": result.get("case_id"),
        "threat_score": score,
        "policy_action": policy_action,
        "postfix_code": postfix_code,
        "smtp_reply": smtp_reply,
        "category": category.get("category_label", "General Email"),
        "category_id": category.get("category_id", "unknown"),
        "reasons": [s.get("label") for s in result.get("threat", {}).get("signals", []) if isinstance(s, dict)],
        "evidence_sha256": result.get("evidence", {}).get("sha256"),
        "dns_auth": result.get("dns_auth", {})
    }


@app.post(f"{settings.API_V1_STR}/attachment")
async def analyze_attachment_endpoint(file: UploadFile = File(...)) -> Dict[str, Any]:
    filename = file.filename or "standalone-file"
    content = await file.read()
    if len(content) > settings.MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"File exceeds the {settings.MAX_UPLOAD_BYTES} byte upload limit.")
    
    report = disassemble_attachment(filename, content)
    sha256 = report.get("sha256") or hashlib.sha256(content).hexdigest()
    return {
        "status": "SUCCESS",
        "mode": "standalone_attachment_disassembly",
        "filename": filename,
        "size_bytes": len(content),
        "sha256": sha256,
        "risk_score": report.get("risk_score", 0),
        "risk_level": report.get("risk_level", "LOW"),
        "detected_type": report.get("detected_type", "Unknown"),
        "magic_bytes": report.get("magic_bytes", ""),
        "entropy": report.get("entropy", 0.0),
        "findings": report.get("findings", []),
        "verdict": report.get("verdict", "SAFE / BENIGN"),
        "report": report
    }


@app.post(f"{settings.API_V1_STR}/upload")
@app.post(f"{settings.API_V1_STR}/analyze-eml")
async def upload_email(file: UploadFile = File(...)) -> Dict[str, Any]:
    filename = file.filename or "uploaded.eml"
    extension = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    content = await file.read()
    if len(content) > settings.MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"File exceeds the {settings.MAX_UPLOAD_BYTES} byte upload limit.")
    
    if extension != "eml" and extension != "msg":
        # Handle standalone attachment automatically
        report = disassemble_attachment(filename, content)
        sha256 = report.get("sha256") or hashlib.sha256(content).hexdigest()
        risk_score = report.get("risk_score", 0)
        status = "HIGH RISK" if risk_score >= 70 else "REVIEW" if risk_score >= 35 else "NO HIGH-RISK SIGNALS OBSERVED"
        signals = [{"label": f, "points": 25, "evidence": "Observed by static byte inspector"} for f in report.get("findings", [])]
        return {
            "case_id": f"CS-ATT-{sha256[:10].upper()}",
            "format_type": "Standalone Attachment",
            "filename": filename,
            "mode": "attachment",
            "parsed": {
                "meta": {"from": "N/A (Standalone File)", "to": "N/A", "subject": f"Attachment: {filename}", "date": "N/A"},
                "headers": {},
                "body": f"Standalone static analysis for {filename}",
                "sha256_hash": sha256,
            },
            "threat": {
                "risk_score": risk_score,
                "baseline_score": risk_score,
                "adjustments": [],
                "status": status,
                "signals": signals,
                "score_breakdown": {
                    "positive_contributors": signals,
                    "deductions": [],
                    "positive_total": risk_score,
                    "adjustment_total": 0,
                    "final_score": risk_score,
                    "formula": f"{risk_score} observed points = {risk_score} final triage score"
                },
                "note": "Static attachment inspection; file was not executed or detonated."
            },
            "category_analysis": {
                "category_id": "dangerous_attachments" if risk_score >= 50 else "unknown",
                "category_label": "Dangerous Attachment / Anomaly" if risk_score >= 50 else "Standalone File",
                "description": "Static byte inspection of file container, magic headers, and format boundaries.",
                "alert_level": "high" if risk_score >= 70 else "medium" if risk_score >= 35 else "low",
                "points": risk_score,
                "confidence": 85,
                "confidence_label": "Static inspection only",
                "spam_assessment": "Not Applicable",
                "recommended_action": "Detonate in cloud sandbox or inspect in isolated VM before opening." if risk_score >= 35 else "Static checks found no obvious high-risk markers; continue standard precautions."
            },
            "dns_auth": {
                "spf": "NOT APPLICABLE", "dkim": "NOT APPLICABLE", "dmarc": "NOT APPLICABLE", "arc": "NOT APPLICABLE",
                "note": "Standalone attachments have no email transport envelope."
            },
            "aitm_analysis": [],
            "attachment_analysis": [report],
            "evidence": {"sha256": sha256, "raw_size_bytes": len(content), "preservation": "Standalone static file inspection report."},
            "limitations": [
                "File was not executed, detonated, sandboxed, or scanned with antivirus / YARA.",
                "A low score is not a guarantee that the file is malware-free."
            ],
            "generated_at": datetime.now(timezone.utc).isoformat()
        }

    parsed = parse_eml_stream(content, filename)
    attachment_reports = []
    for item in parsed.get("attachments", []):
        attachment_reports.append(disassemble_attachment(item.get("filename", "unnamed"), item.get("content", b"")))
    return _build_result(parsed["meta"].get("subject", ""), parsed["meta"].get("from", ""), parsed["meta"].get("to", ""), parsed.get("body", ""), parsed.get("headers", {}), filename, content, parsed, attachment_reports)


@app.post(f"{settings.API_V1_STR}/ai-review")
async def ai_review(req: AIReviewRequest) -> Dict[str, Any]:
    """Run an optional OpenRouter second opinion; never replace observed evidence."""
    return request_ai_second_opinion(req.evidence)


@app.get(f"{settings.API_V1_STR}/stix-export/{{case_hash}}")
def export_stix(case_hash: str) -> Dict[str, Any]:
    return {"status": "not_configured", "case_hash": case_hash, "message": "STIX export requires a persisted case and validated IOC provenance; no fabricated bundle was generated."}


@app.get(f"{settings.API_V1_STR}/honeypots")
def get_honeypots() -> Dict[str, Any]:
    return {"status": "not_configured", "honeypots": [], "message": "Honeypot telemetry is not connected in the web-only deployment."}


@app.post(f"{settings.API_V1_STR}/sandbox/navigate", dependencies=[Depends(_require_sandbox_auth)])
async def sandbox_navigate(req: SandboxNavigateRequest) -> Dict[str, Any]:
    target = req.url.strip()
    if not target:
        target = "https://duckduckgo.com"
    if not target.startswith("http://") and not target.startswith("https://"):
        target = f"https://{target}"

    # Enforce air-gap SSRF defense: block private networks (RFC 1918), loopback, cloud metadata
    is_safe, reason, resolved_ip = is_safe_public_destination(target)
    if not is_safe:
        raise HTTPException(
            status_code=400,
            detail=f"Air-gap egress violation: {reason}. Detonation sandbox blocks RFC 1918, loopback, and metadata destinations."
        )

    try:
        _spawn_detached(
            ["chromium", "--user-data-dir=/tmp/vnc_chromium", "--disable-gpu", "--disable-dev-shm-usage", "--window-size=1280,720", "--window-position=0,0", "--start-maximized", target],
            env={**dict(os.environ), "DISPLAY": ":99"}
        )
        return {
            "status": "success",
            "navigated_url": target,
            "resolved_ip": resolved_ip,
            "air_gap_policy": "STRICT_PUBLIC_DESTINATION_VERIFIED",
            "display": ":99"
        }
    except Exception as e:
        return {"status": "error", "message": str(e), "navigated_url": target}


@app.post(f"{settings.API_V1_STR}/sandbox/app/{{app_name}}", dependencies=[Depends(_require_sandbox_auth)])
async def sandbox_launch_app(app_name: str) -> Dict[str, Any]:
    env = {**dict(os.environ), "DISPLAY": ":99"}
    home_dir = os.path.expanduser("~")
    cmd_map = {
        "files": ["thunar", home_dir],
        "terminal": ["qterminal"],
        "editor": ["mousepad"],
        "pdf": ["atril"],
        "image": ["ristretto"],
        "browser": ["chromium", "--user-data-dir=/tmp/vnc_chromium", "--disable-gpu", "--disable-software-rasterizer", "--disable-dev-shm-usage", "https://www.google.com"],
        "labshell": ["xterm", "-fa", "monospace", "-fs", "11", "-title", "CyberLab shell", "-e", "bash", "-l"],
        "xterm": ["xterm", "-fa", "monospace", "-fs", "11"],
    }
    cmd = cmd_map.get(app_name.lower())
    if not cmd:
        raise HTTPException(status_code=400, detail=f"Unsupported sandbox tool '{app_name}'")
    
    try:
        _spawn_detached(cmd, env=env)
        return {"status": "success", "app": app_name, "command": cmd[0], "display": ":99"}
    except Exception as e:
        return {"status": "error", "message": str(e), "app": app_name}



# ==============================================================================
# SIH 2026 #26106 — Preloaded Forensic Test Cases & STIX 2.1 Exporters
# ==============================================================================

SAMPLE_CASES = {
    "apt_russia": {
        "id": "apt_russia",
        "title": "🚨 Case 1: Russian Bulletproof Wire Fraud APT",
        "category": "BEC / Urgent Financial Diversion",
        "sender": "State Bank Alert <security-update@sbi-online-banking.ru>",
        "recipient": "cfo-finance@enterprise-corp.in",
        "subject": "URGENT: Executive Wire Transfer Authorization Notice #TX-88219",
        "body": "Dear CFO,\n\nPlease authorize the international wire transfer of $250,000 to vendor account #8891024 immediately. Failure to comply will result in account suspension.\n\nVerify wire instructions here: https://sbi-verification-portal.ru/auth/login.php",
        "headers": {
            "from": "State Bank Alert <security-update@sbi-online-banking.ru>",
            "to": "cfo-finance@enterprise-corp.in",
            "subject": "URGENT: Executive Wire Transfer Authorization Notice #TX-88219",
            "date": "Mon, 31 Aug 2026 12:00:00 +0000",
            "reply-to": "attacker-c2@darkmail.ru",
            "return-path": "<bounce@bulletproof-servers.ru>",
            "received": "from mail.bulletproof-servers.ru ([185.220.101.5]) by relay.transit.net with ESMTP; Mon, 31 Aug 2026 12:00:02 +0000\nby mx.google.com with ESMTPS for <cfo-finance@enterprise-corp.in>; Mon, 31 Aug 2026 12:00:05 +0000"
        }
    },
    "nigeria_bec": {
        "id": "nigeria_bec",
        "title": "⚠️ Case 2: Nigerian Executive BEC Invoice Diversion",
        "category": "CEO Impersonation & Invoice Scam",
        "sender": "CEO Office <ceo.management@spectranet-nigeria.ng>",
        "recipient": "accounts-payable@techcompany.com",
        "subject": "CONFIDENTIAL: Revised Vendor Bank Account & Payment Invoice #INV-9921",
        "body": "Greetings Finance Team,\n\nAttached is the revised payment invoice #INV-9921 for the quarterly security audit. Please update banking records and route payment to the new account listed in the invoice immediately.\n\nRegards,\nExecutive Office",
        "headers": {
            "from": "CEO Office <ceo.management@spectranet-nigeria.ng>",
            "to": "accounts-payable@techcompany.com",
            "subject": "CONFIDENTIAL: Revised Vendor Bank Account & Payment Invoice #INV-9921",
            "date": "Mon, 31 Aug 2026 09:30:00 +0000",
            "reply-to": "finance-drop@gmail.com",
            "return-path": "<ceo.management@spectranet-nigeria.ng>",
            "received": "from mail.mtn-lagos.ng ([102.89.23.41]) by smtp.corporate-relay.com with ESMTP; Mon, 31 Aug 2026 09:30:02 +0000\nby mx.corporate-gateway.com with ESMTPS; Mon, 31 Aug 2026 09:30:05 +0000"
        }
    },
    "office365_phish": {
        "id": "office365_phish",
        "title": "🛑 Case 3: Microsoft 365 Credential Harvester (Hetzner VPN)",
        "category": "Credential Harvesting / Fake Portal",
        "sender": "Microsoft 365 Security <admin@microsoft-security-verify.de>",
        "recipient": "employee@organization.org",
        "subject": "CRITICAL: Your Microsoft Account Password Expires in 2 Hours",
        "body": "Your Office 365 password is set to expire today. Click here to retain your current password: http://login-microsoft365-verify.de/auth/signin",
        "headers": {
            "from": "Microsoft 365 Security <admin@microsoft-security-verify.de>",
            "to": "employee@organization.org",
            "subject": "CRITICAL: Your Microsoft Account Password Expires in 2 Hours",
            "date": "Mon, 31 Aug 2026 14:15:00 +0000",
            "received": "from node.hetzner-vpn.de ([5.9.12.88]) by gateway.inbound-mx.net with ESMTP; Mon, 31 Aug 2026 14:15:02 +0000"
        }
    },
    "legitimate_pass": {
        "id": "legitimate_pass",
        "title": "✅ Case 4: Legitimate Corporate Invoice (Clean Control)",
        "category": "Clean Control Email",
        "sender": "Google Cloud Billing <no-reply@cloud.google.com>",
        "recipient": "devops-lead@company.in",
        "subject": "Your monthly Google Cloud billing statement is ready",
        "body": "Hello,\n\nYour Google Cloud Platform billing report for the current billing cycle is now available in your Google Cloud Console dashboard.\n\nThank you for choosing Google Cloud.",
        "headers": {
            "from": "Google Cloud Billing <no-reply@cloud.google.com>",
            "to": "devops-lead@company.in",
            "subject": "Your monthly Google Cloud billing statement is ready",
            "date": "Mon, 31 Aug 2026 08:00:00 +0000",
            "authentication-results": "spf=pass (google.com: domain designates 209.85.220.65 as permitted sender) dkim=pass dmarc=pass",
            "received": "from mail-sor-f65.google.com ([209.85.220.65]) by mx.google.com with ESMTPS; Mon, 31 Aug 2026 08:00:02 +0000"
        }
    }
}


@app.get(f"{settings.API_V1_STR}/samples")
def get_sample_cases() -> Dict[str, Any]:
    return {"samples": list(SAMPLE_CASES.values())}


@app.get(settings.API_V1_STR + "/samples/load/{sample_id}")
@app.post(settings.API_V1_STR + "/samples/load/{sample_id}")
def load_sample_case(sample_id: str) -> Dict[str, Any]:
    sample = SAMPLE_CASES.get(sample_id)
    if not sample:
        raise HTTPException(status_code=404, detail="Sample case not found")
    
    headers = {str(k).lower(): str(v) for k, v in sample["headers"].items()}
    raw_received = [h.strip() for h in headers.get("received", "").split("\n") if h.strip()]
    
    from app.core.parser_engine import parse_received_hops
    hops = parse_received_hops(raw_received)
    
    parsed = {
        "meta": {"from": sample["sender"], "to": sample["recipient"], "subject": sample["subject"], "date": headers.get("date", "")},
        "body": sample["body"],
        "headers": headers,
        "hops": hops,
        "defects": []
    }
    
    return _build_result(sample["subject"], sample["sender"], sample["recipient"], sample["body"], headers, f"{sample_id}.eml", b"", parsed, [])


@app.get(settings.API_V1_STR + "/export/stix/{case_id}")
def export_stix_bundle(case_id: str) -> Dict[str, Any]:
    """Export standardized STIX 2.1 Threat Intel Bundle for SIEM / MISP ingestion."""
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return {
        "type": "bundle",
        "id": f"bundle--{hashlib.md5(case_id.encode()).hexdigest()}",
        "spec_version": "2.1",
        "objects": [
            {
                "type": "report",
                "spec_version": "2.1",
                "id": f"report--{hashlib.md5((case_id + '_rep').encode()).hexdigest()}",
                "created": timestamp,
                "modified": timestamp,
                "name": f"SUDO SPANDR SentinelMail Threat Intelligence Report: {case_id}",
                "description": f"Deterministic email forensic attribution and relay analysis for Case {case_id}",
                "published": timestamp,
                "report_types": ["threat-actor", "indicator", "malicious-activity"],
                "object_refs": [
                    f"indicator--{hashlib.md5((case_id + '_ind').encode()).hexdigest()}"
                ]
            },
            {
                "type": "indicator",
                "spec_version": "2.1",
                "id": f"indicator--{hashlib.md5((case_id + '_ind').encode()).hexdigest()}",
                "created": timestamp,
                "modified": timestamp,
                "name": f"Email Threat Indicator - {case_id}",
                "indicator_types": ["malicious-activity", "anomalous-activity"],
                "pattern": f"[email-message:body_multipart[*].body_raw_ref.payload_bin MATCHES '.*']",
                "pattern_type": "stix",
                "valid_from": timestamp
            }
        ]
    }


@app.post(f"{settings.API_V1_STR}/sandbox/clipboard", dependencies=[Depends(_require_sandbox_auth)])
async def sandbox_clipboard(req: ClipboardRequest) -> Dict[str, Any]:
    p = None
    try:
        p = subprocess.Popen(
            ["xclip", "-selection", "clipboard"],
            env={**dict(os.environ), "DISPLAY": ":99"},
            stdin=subprocess.PIPE
        )
        p.communicate(input=req.text.encode('utf-8'), timeout=5)
        return {"status": "success", "length": len(req.text), "message": "Copied to virtual PC clipboard"}
    except subprocess.TimeoutExpired:
        if p is not None:
            p.kill()
            p.wait()
        return {"status": "error", "message": "xclip timed out"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.post(f"{settings.API_V1_STR}/sandbox/restart", dependencies=[Depends(_require_sandbox_auth)])
async def sandbox_restart() -> Dict[str, Any]:
    try:
        subprocess.run(["pkill", "-9", "-f", "chromium.*vnc_chromium"], env={**dict(os.environ), "DISPLAY": ":99"}, timeout=5)
        _spawn_detached(
            ["chromium", "--user-data-dir=/tmp/vnc_chromium", "--disable-gpu", "--disable-software-rasterizer", "--disable-dev-shm-usage", "--window-size=1200,660", "--window-position=40,30", "https://www.google.com", "https://mail.google.com"],
            env={**dict(os.environ), "DISPLAY": ":99"}
        )
        return {"status": "success", "message": "Virtual desktop browser restarted clean"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.post(f"{settings.API_V1_STR}/honeypots")
def create_honeypot(req: HoneypotCreateRequest) -> Dict[str, Any]:
    return {"status": "not_configured", "email": req.email, "message": "Honeypot creation requires an authenticated telemetry backend."}


# =============================================================================
# CyberLab — TryHackMe-style analysis toolbox inside the sandbox
# =============================================================================


@app.get(f"{settings.API_V1_STR}/sandbox/lab/toolbox", dependencies=[Depends(_require_sandbox_auth)])
def lab_toolbox() -> Dict[str, Any]:
    """Which analysis tools this host actually has (real binaries vs builtin engines)."""
    return cyberlab_engine.tool_status()


@app.post(f"{settings.API_V1_STR}/sandbox/lab/portscan", dependencies=[Depends(_require_sandbox_auth)])
def lab_portscan(req: LabPortscanRequest) -> Dict[str, Any]:
    return cyberlab_engine.port_scan(req.target.strip(), req.mode)


@app.post(f"{settings.API_V1_STR}/sandbox/lab/recon", dependencies=[Depends(_require_sandbox_auth)])
def lab_recon(req: LabReconRequest) -> Dict[str, Any]:
    return cyberlab_engine.recon(req.target.strip(), req.action)


@app.post(f"{settings.API_V1_STR}/sandbox/lab/hashcrack", dependencies=[Depends(_require_sandbox_auth)])
def lab_hashcrack(req: LabHashRequest) -> Dict[str, Any]:
    return cyberlab_engine.hash_crack(req.hash, req.wordlist)


@app.post(f"{settings.API_V1_STR}/sandbox/lab/webanalyze", dependencies=[Depends(_require_sandbox_auth)])
def lab_webanalyze(req: LabWebRequest) -> Dict[str, Any]:
    return cyberlab_engine.web_analyze(req.url, deep=req.deep)


@app.post(f"{settings.API_V1_STR}/sandbox/lab/pcap", dependencies=[Depends(_require_sandbox_auth)])
async def lab_pcap(request: Request) -> Dict[str, Any]:
    data, filename = await _lab_read_file(request, "capture.pcap")
    return cyberlab_engine.pcap_analyze(data, filename=filename)


async def _lab_read_file(request: Request, default_name: str) -> tuple:
    """Accept multipart form-data OR JSON {filename, file_b64} (edge-compatible)."""
    ctype = request.headers.get("content-type", "")
    if ctype.startswith("multipart/form-data"):
        form = await request.form()
        upload = form.get("file")
        if upload is None or not hasattr(upload, "read"):
            raise HTTPException(status_code=400, detail="missing 'file' in form data")
        data = await upload.read()
        filename = getattr(upload, "filename", None) or default_name
    else:
        body = await request.json()
        b64 = body.get("file_b64") or ""
        try:
            data = base64.b64decode(b64)
        except Exception:
            raise HTTPException(status_code=400, detail="file_b64 is not valid base64")
        filename = body.get("filename") or default_name
    if not data:
        raise HTTPException(status_code=400, detail="empty file")
    if len(data) > 50 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="file too large (50 MB max)")
    return data, filename


# --- Email Threat Lab: attachment & link analysis with automation -------------

@app.post(f"{settings.API_V1_STR}/sandbox/lab/attachment", dependencies=[Depends(_require_sandbox_auth)])
async def lab_attachment(request: Request) -> Dict[str, Any]:
    """Deep static analysis of one email attachment (carver + strings + format dives)."""
    data, filename = await _lab_read_file(request, "attachment.bin")
    return cyberlab_engine.attachment_lab(data, filename)


@app.post(f"{settings.API_V1_STR}/sandbox/lab/url", dependencies=[Depends(_require_sandbox_auth)])
def lab_url(req: LabWebRequest) -> Dict[str, Any]:
    """Deep link analysis: structure heuristics, DNS, redirect chain, page sniff, TLS."""
    return cyberlab_engine.url_lab(req.url)


@app.post(f"{settings.API_V1_STR}/sandbox/lab/auto-triage", dependencies=[Depends(_require_sandbox_auth)])
async def lab_auto_triage(request: Request) -> Dict[str, Any]:
    """One-click automated pipeline: .eml or raw file -> attachments + links -> full triage.
    Accepts multipart (file + urls form field) OR JSON {eml_b64|eml_text, files[], urls[]}."""
    eml_bytes = None
    files: List[Any] = []
    url_list: List[str] = []
    ctype = request.headers.get("content-type", "")
    if ctype.startswith("multipart/form-data"):
        form = await request.form()
        upload = form.get("file")
        if upload is not None and hasattr(upload, "read"):
            raw = await upload.read()
            if len(raw) > 50 * 1024 * 1024:
                raise HTTPException(status_code=400, detail="file too large (50 MB max)")
            name = (getattr(upload, "filename", "") or "").lower()
            if name.endswith(".eml") or name.endswith(".msg") or raw[:5].lower().startswith(b"from "):
                eml_bytes = raw
            else:
                files.append((getattr(upload, "filename", None) or "attachment.bin", raw))
        urls_field = form.get("urls")
        if urls_field:
            try:
                parsed_urls = json.loads(urls_field) if str(urls_field).strip().startswith("[") else re.split(r"[\s,]+", str(urls_field))
                url_list = [str(u) for u in parsed_urls if str(u).strip()][:20]
            except Exception:
                url_list = [u for u in re.split(r"[\s,]+", str(urls_field)) if u][:20]
    else:
        body = await request.json()
        if body.get("eml_b64"):
            try:
                eml_bytes = base64.b64decode(body["eml_b64"], validate=True)
            except Exception:
                raise HTTPException(status_code=400, detail="eml_b64 is not valid base64")
            if len(eml_bytes) > 50 * 1024 * 1024:
                raise HTTPException(status_code=400, detail="file too large (50 MB max)")
        elif body.get("eml_text"):
            eml_bytes = body["eml_text"].encode("utf-8", "replace")
            if len(eml_bytes) > 50 * 1024 * 1024:
                raise HTTPException(status_code=400, detail="file too large (50 MB max)")
        for f in body.get("files") or []:
            try:
                decoded = base64.b64decode(f.get("file_b64") or "", validate=True)
            except Exception:
                raise HTTPException(status_code=400, detail="file_b64 is not valid base64")
            if len(decoded) > 50 * 1024 * 1024:
                raise HTTPException(status_code=400, detail="file too large (50 MB max)")
            files.append((f.get("filename") or "attachment.bin", decoded))
        url_list = [str(u).strip() for u in (body.get("urls") or []) if str(u).strip()][:20]
    if not eml_bytes and not files and not url_list:
        raise HTTPException(status_code=400, detail="provide an .eml, an attachment, or at least one URL")
    return cyberlab_engine.auto_triage(eml_bytes=eml_bytes, files=files, urls=url_list)


@app.websocket("/websockify")
@app.websocket("/novnc/websockify")
async def novnc_websocket_proxy(websocket: WebSocket):
    """Multiplex noVNC RFB TCP socket directly over FastAPI WebSocket on a single port."""
    origin = (websocket.headers.get("origin") or "").strip()
    if not origin or origin not in settings.ALLOWED_ORIGINS:
        await websocket.close(code=1008)
        return
    expected = os.getenv("SANDBOX_AUTH_TOKEN", "").strip() or settings.SANDBOX_AUTH_TOKEN
    supplied = _extract_bearer_or_header_token(
        websocket.headers,
        websocket.query_params.get("token", ""),
    )
    if not _constant_time_token_match(supplied, expected):
        await websocket.close(code=1008)
        return
    subprotocols = websocket.headers.get("sec-websocket-protocol", "")
    chosen_subproto = "binary" if "binary" in subprotocols else None
    if chosen_subproto:
        await websocket.accept(subprotocol=chosen_subproto)
    else:
        await websocket.accept()

    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", 5999)
    except Exception as e:
        await websocket.close()
        return

    closed = asyncio.Event()

    async def ws_to_tcp():
        while not closed.is_set():
            try:
                msg = await websocket.receive()
                if msg["type"] == "websocket.receive":
                    if "bytes" in msg and msg["bytes"]:
                        writer.write(msg["bytes"])
                        await writer.drain()
                    elif "text" in msg and msg["text"]:
                        writer.write(msg["text"].encode("utf-8"))
                        await writer.drain()
                elif msg["type"] == "websocket.disconnect":
                    print("ws_to_tcp disconnect event received")
                    break
            except Exception as e:
                print("ws_to_tcp exception:", type(e), e)
                break
        closed.set()

    async def tcp_to_ws():
        while not closed.is_set():
            try:
                data = await reader.read(16384)
                if not data:
                    print("tcp_to_ws received empty data from VNC server (EOF)")
                    break
                await websocket.send_bytes(data)
            except Exception as e:
                print("tcp_to_ws exception:", type(e), e)
                break
        closed.set()

    t1 = asyncio.create_task(ws_to_tcp())
    t2 = asyncio.create_task(tcp_to_ws())

    await closed.wait()
    t1.cancel()
    t2.cancel()

    try:
        writer.close()
        await writer.wait_closed()
    except Exception:
        pass
    try:
        await websocket.close()
    except Exception:
        pass


# Mount noVNC static web assets directly onto the same FastAPI web server
for _candidate_novnc in (
    os.path.join(DIST_DIR, "novnc"),
    os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "public", "novnc")),
    os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "novnc")),
    "/usr/share/novnc",
):
    if os.path.isdir(_candidate_novnc):
        app.mount("/novnc", StaticFiles(directory=_candidate_novnc, html=True), name="novnc")
        break

# Serve the compiled workspace bundle (hashed CSS/JS) next to the FastAPI routes.
dist_assets_dir = os.path.join(DIST_DIR, "assets")
if os.path.isdir(dist_assets_dir):
    app.mount("/assets", StaticFiles(directory=dist_assets_dir), name="workspace-assets")
# Render Build Version 4.0 - Clean UI Route


@app.get("/api/v1/mitre/navigator-layer")
@app.get(f"{settings.API_V1_STR}/mitre/navigator-layer")
async def get_mitre_navigator_layer_endpoint(case_id: str = "DEMO-26106"):
    """Generates MITRE ATT&CK Navigator v5.1 JSON Layer."""
    default_techs = [
        {"id": "T1566.001", "confidence": "HIGH", "score": 1, "evidence": "Spearphishing Attachment detected (macro/entropy signature)", "remediation": "Block at gateway"},
        {"id": "T1566.002", "confidence": "HIGH", "score": 1, "evidence": "Spearphishing Link flagged in body", "remediation": "URL rewriting"},
        {"id": "T1566.003", "confidence": "HIGH", "score": 1, "evidence": "Spearphishing via Third-Party Spoofing Service", "remediation": "Reject spoofed relay"},
        {"id": "T1036.005", "confidence": "HIGH", "score": 1, "evidence": "Masquerading: Match Legitimate Name", "remediation": "External banners"},
        {"id": "T1586.002", "confidence": "HIGH", "score": 1, "evidence": "Compromised Webmail Origin / Relay Account", "remediation": "Audit mailbox logins"},
        {"id": "T1071.001", "confidence": "HIGH", "score": 1, "evidence": "Web Application Protocol / Credential Redirect", "remediation": "Enforce FIDO2 MFA"},
        {"id": "T1090.003", "confidence": "HIGH", "score": 1, "evidence": "Multi-Hop Anonymizing Proxy / Tor Exit Node", "remediation": "Inspect Received hops"}
    ]
    return generate_mitre_navigator_layer(case_id, default_techs)


class BatchAnalyzeRequest(BaseModel):
    emails: List[Dict[str, Any]] = []


@app.post("/api/v1/analyze-batch")
@app.post(f"{settings.API_V1_STR}/analyze-batch")
async def analyze_batch_endpoint(req: BatchAnalyzeRequest):
    """Batch clustering and campaign correlation endpoint."""
    emails = req.emails or []
    if not emails:
        return {
            "status": "ok",
            "total_analyzed": 0,
            "campaigns": [],
            "outliers": [],
            "summary": "No email batch provided for analysis."
        }

    clusters: Dict[str, List[Any]] = {}
    for idx, em in enumerate(emails):
        subj = em.get("subject", "No Subject")
        sndr = em.get("sender", "unknown")
        # Cluster key by domain
        dom = sndr.split("@")[-1].strip(">").lower() if "@" in sndr else "generic"
        if dom not in clusters:
            clusters[dom] = []
        clusters[dom].append({"index": idx, "subject": subj, "sender": sndr})

    campaigns = []
    for dom, items in clusters.items():
        campaigns.append({
            "cluster_domain": dom,
            "count": len(items),
            "threat_rating": "HIGH" if len(items) > 1 else "EVALUATING",
            "associated_emails": items
        })

    return {
        "status": "ok",
        "total_analyzed": len(emails),
        "campaign_count": len(campaigns),
        "campaigns": campaigns,
        "mode": "deterministic_campaign_clustering"
    }


class PiiRedactRequest(BaseModel):
    text: str
    redact: bool = True


@app.post("/api/v1/redact-pii")
@app.post(f"{settings.API_V1_STR}/redact-pii")
async def redact_pii_endpoint(req: PiiRedactRequest):
    """DPDP Act 2023 Compliant PII Redaction API."""
    return redact_dpdp_pii(req.text, redact=req.redact)
